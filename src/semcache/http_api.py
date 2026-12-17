"""Minimal HTTP front for the same pipeline the command-line demo uses (for the load balancer).

    python -m semcache.http_api --port 8080

    GET  /health   no token; 200 when this instance is ready, else 503 (the load balancer's check)
    GET  /status   token required: model, embedding and approach status
    POST /ask      token required: {"question": "...", "approach": "semantic_calibrated"}
                   503 + Retry-After when SEMCACHE_MAX_INFLIGHT requests are already in progress

The token is sent in the X-Api-Token header. It comes from SEMCACHE_API_TOKEN (tests) or from the
SSM Parameter Store parameter named in SEMCACHE_API_TOKEN_PARAM (the instance role may read only
that parameter). Without a token the server refuses to start. Question text, answers and the
token are never logged.
"""

import argparse
import hmac
import json
import logging
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from .config import Settings
from .experiments.runner import ARMS
from .llm import LLMError
from .logging_setup import configure_logging, log_event
from .service import CacheService, Unavailable

MAX_BODY = 16 * 1024
DEFAULT_APPROACH = "semantic_calibrated"
MAX_ACTIVE = 4  # requests inside the pipeline at once; the rest wait
# Admission control: at most this many /ask requests are accepted at once (running + waiting).
# Beyond that the instance answers 503 with Retry-After instead of queueing the request, because a
# queued request can outlive the load balancer's idle timeout and then fail as a 504.
# The load balancer does NOT retry or re-route a 503; the client has to retry.
DEFAULT_MAX_INFLIGHT = 2
DEFAULT_RETRY_AFTER = 30  # seconds, sent in the Retry-After header


def _positive_int(env, name: str, default: int) -> int:
    try:
        return max(1, int(env.get(name, default)))
    except ValueError:
        return default


def load_token(env=os.environ) -> str:
    token = env.get("SEMCACHE_API_TOKEN", "")
    if not token and env.get("SEMCACHE_API_TOKEN_PARAM"):
        import boto3

        ssm = boto3.client("ssm", region_name=env.get("AWS_REGION") or env.get("AWS_DEFAULT_REGION")
                           or Settings().aws_region)
        token = ssm.get_parameter(Name=env["SEMCACHE_API_TOKEN_PARAM"], WithDecryption=True)[
            "Parameter"]["Value"]
    if len(token) < 16:
        raise SystemExit("no API token (16+ characters): set SEMCACHE_API_TOKEN_PARAM or "
                         "SEMCACHE_API_TOKEN")
    return token


class ApiServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, service: CacheService, token: str,
                 max_inflight: int = DEFAULT_MAX_INFLIGHT, retry_after: int = DEFAULT_RETRY_AFTER):
        super().__init__(address, Handler)
        self.service = service
        self.token = token.encode()
        self.ready = threading.Event()
        self.gate = threading.BoundedSemaphore(MAX_ACTIVE)
        self.max_inflight = max_inflight
        self.retry_after = retry_after
        self._inflight = 0
        self._inflight_lock = threading.Lock()

    def try_admit(self) -> bool:
        """Take one admission slot without waiting; False when the instance is full."""
        with self._inflight_lock:
            if self._inflight >= self.max_inflight:
                return False
            self._inflight += 1
            return True

    def release(self) -> None:
        with self._inflight_lock:
            self._inflight -= 1


class Handler(BaseHTTPRequestHandler):
    server: ApiServer
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):  # the access log is written by log_event, without content
        pass

    def _send(self, status: int, body: dict, headers: dict | None = None) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for name, value in (headers or {}).items():
            self.send_header(name, str(value))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        self._status = status

    def _authorised(self) -> bool:
        given = self.headers.get("X-Api-Token", "").encode()
        return hmac.compare_digest(given, self.server.token)

    def _finish(self, started: float) -> None:
        log_event("http_request", method=self.command, path=urlparse(self.path).path,
                  status=getattr(self, "_status", 0), ms=round((time.perf_counter() - started) * 1000))

    def do_GET(self):
        started = time.perf_counter()
        path = urlparse(self.path).path
        if path == "/health":
            ok = self.server.ready.is_set()
            self._send(200 if ok else 503, {"status": "ok" if ok else "starting"})
        elif not self._authorised():
            self._send(401, {"error": "unauthorised"})
        elif path == "/status":
            self._send(200, self.server.service.status())
        else:
            self._send(404, {"error": "not found"})
        self._finish(started)

    def do_POST(self):
        started = time.perf_counter()
        try:
            self._post()
        finally:
            self._finish(started)

    def _post(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        # read (a bounded amount of) the body first, so every answer reaches a client that is sending
        raw = self.rfile.read(length) if 0 < length <= 1 << 20 else b""
        if not 0 < length <= 1 << 20:
            self.close_connection = True
        if urlparse(self.path).path != "/ask":
            return self._send(404, {"error": "not found"})
        if not self._authorised():
            return self._send(401, {"error": "unauthorised"})
        if not 0 < length <= MAX_BODY:
            return self._send(400, {"error": "body missing or larger than 16 KiB"})
        try:
            body = json.loads(raw)
            question, approach = body["question"], body.get("approach", DEFAULT_APPROACH)
            if approach not in ARMS:
                raise ValueError("unknown approach")
        except (ValueError, KeyError, TypeError):
            return self._send(400, {"error": "expected JSON {\"question\": str, \"approach\": one of "
                                    + ", ".join(ARMS) + "}"})
        if not self.server.try_admit():
            wait = self.server.retry_after
            return self._send(503, {"error": "overloaded", "retry_after_seconds": wait},
                              {"Retry-After": wait})
        try:
            with self.server.gate:
                try:
                    result = self.server.service.query(question, approach)
                except ValueError as exc:
                    return self._send(400, {"error": str(exc)})
                except Unavailable as exc:
                    return self._send(503, {"error": str(exc)})
                except LLMError as exc:  # provider messages can carry account details: type only
                    return self._send(502, {"error": f"model call failed ({type(exc.__cause__ or exc).__name__})"})
        finally:
            self.server.release()
        self._send(200, result)


def warm_up_llm(settings: Settings, timeout: float = 240) -> None:
    """Best effort: have a local Ollama load the model now, so the first request is not slow."""
    if settings.llm_provider != "openai_compatible" or "11434" not in settings.llm_base_url:
        return
    base = settings.llm_base_url.removesuffix("/v1")
    request = urllib.request.Request(
        base + "/api/generate", method="POST", headers={"Content-Type": "application/json"},
        data=json.dumps({"model": settings.llm_model, "keep_alive": -1}).encode())
    urllib.request.urlopen(request, timeout=timeout).read()


def make_server(service: CacheService, token: str, host="0.0.0.0", port=8080,
                max_inflight: int | None = None, retry_after: int | None = None,
                env=os.environ) -> ApiServer:
    """max_inflight / retry_after default to SEMCACHE_MAX_INFLIGHT / SEMCACHE_RETRY_AFTER_SECONDS."""
    return ApiServer(
        (host, port), service, token,
        max_inflight or _positive_int(env, "SEMCACHE_MAX_INFLIGHT", DEFAULT_MAX_INFLIGHT),
        retry_after or _positive_int(env, "SEMCACHE_RETRY_AFTER_SECONDS", DEFAULT_RETRY_AFTER))


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args(argv)
    settings = Settings()
    configure_logging(settings.log_file, console=True)
    token = load_token()
    service = CacheService(settings)
    service.start()
    server = make_server(service, token, args.host, args.port)

    def ready_when_warm():
        try:
            warm_up_llm(settings)
        except Exception as exc:  # serve anyway; the first request loads the model
            log_event("warm_up_failed", logging.WARNING, error=type(exc).__name__)
        server.ready.set()
        log_event("http_ready", port=args.port)

    threading.Thread(target=ready_when_warm, daemon=True).start()
    try:
        server.serve_forever()
    finally:
        server.server_close()
        service.stop()


if __name__ == "__main__":
    main()
