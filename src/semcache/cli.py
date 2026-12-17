"""Command-line demonstration of the four caching approaches.

    python -m semcache.cli                      # interactive
    python -m semcache.cli --ask "question"     # one or more questions, then exit

Every answer comes from the real pipeline: the selected approach's own cache, the real
embedding model for the semantic approaches, and the configured LLM. Nothing is faked.
"""

import argparse
import sys
import textwrap

from .config import PROJECT_ROOT, Settings
from .experiments.runner import ARMS
from .llm import LLMError
from .logging_setup import configure_logging
from .service import APPROACHES, CacheService, Unavailable

RESULTS_FILE = PROJECT_ROOT / "docs" / "final_results" / "FINAL_RESULTS_TABLES.md"
DEFAULT_APPROACH = "semantic_calibrated"
ALIASES = {
    "1": "no_cache", "none": "no_cache", "no": "no_cache",
    "2": "exact_match", "exact": "exact_match",
    "3": "semantic_fixed", "fixed": "semantic_fixed",
    "4": "semantic_calibrated", "calibrated": "semantic_calibrated",
}
HELP = """\
Type a question and press Enter. Commands:
  /approach <1-4|name>  choose the caching approach (no argument: show the current one)
  /approaches           list the four approaches and their thresholds
  /compare <question>   ask the same question with all four approaches (model calls are slow)
  /stats                hit rate, latency and tokens per approach in this session
  /results              verified held-out results from the cloud experiments
  /status               model and embedding status
  /reset [name|all]     empty one cache, or all four (default: all)
  /help  /quit"""


def resolve(name: str) -> str | None:
    name = name.strip().lower().replace("-", "_")
    return name if name in ARMS else ALIASES.get(name)


def ms(value) -> str:
    return "-" if value is None else f"{value:,.1f}"


class Demo:
    def __init__(self, service: CacheService, out=sys.stdout):
        self.service = service
        self.out = out
        self.approach = DEFAULT_APPROACH
        self._pick_available()

    def say(self, text: str = "") -> None:
        print(text, file=self.out, flush=True)

    # setup

    def _info(self) -> dict:
        return {a["id"]: a for a in self.service.status()["approaches"]}

    def _pick_available(self) -> None:
        info = self._info()
        if not info[self.approach]["available"]:
            self.approach = next((a for a in ARMS if info[a]["available"]), self.approach)

    def banner(self) -> None:
        status = self.service.status()
        llm, emb = status["llm"], status["embedding"]
        self.say("Semantic caching demo (CS489)")
        self.say(f"  Model      : {llm['model'] or 'none'} via {llm['provider']}"
                 f"  [{llm['state']}]  temperature {llm['temperature']}, max {llm['max_tokens']} tokens")
        self.say(f"  Embedding  : {emb['model']}  [{'loaded' if emb['loaded'] else emb['detail']}]")
        self.say(f"  Approach   : {APPROACHES[self.approach][0]}   (change with /approach 1-4)")
        self.say("  Type a question, or /help.")
        self.say()

    # commands

    def handle(self, line: str) -> bool:
        """Return False to stop."""
        line = line.strip()
        if not line:
            return True
        if not line.startswith("/"):
            self.ask(line)
            return True
        command, _, rest = line[1:].partition(" ")
        command, rest = command.lower(), rest.strip()
        if command in ("quit", "exit", "q"):
            return False
        handler = {
            "help": lambda: self.say(HELP), "approach": lambda: self.set_approach(rest),
            "approaches": self.list_approaches, "compare": lambda: self.compare(rest),
            "stats": self.stats, "results": self.results, "status": self.show_status,
            "reset": lambda: self.reset(rest),
        }.get(command)
        if handler is None:
            self.say(f"Unknown command /{command}. Type /help.")
        else:
            handler()
        return True

    def set_approach(self, name: str) -> None:
        if not name:
            self.say(f"Current approach: {APPROACHES[self.approach][0]} ({self.approach})")
            return
        chosen = resolve(name)
        if chosen is None:
            self.say("Unknown approach. Use 1-4 or: " + ", ".join(ARMS))
            return
        reason = self._info()[chosen]["reason"]
        if reason:
            self.say(f"{chosen} is not available: {reason}")
            return
        self.approach = chosen
        self.say(f"Approach set to {APPROACHES[chosen][0]}.")

    def list_approaches(self) -> None:
        for number, approach in enumerate(self._info().values(), 1):
            threshold = "" if approach["threshold"] is None else f"  threshold {approach['threshold']:.2f}"
            mark = "*" if approach["id"] == self.approach else " "
            state = "" if approach["available"] else "  [not available]"
            self.say(f" {mark}{number}  {approach['label']}{threshold}{state}")
            self.say(f"      {approach['description']}")

    def show_status(self) -> None:
        status = self.service.status()
        llm, emb = status["llm"], status["embedding"]
        self.say(f"Model     : {llm['model']} ({llm['provider']}), state {llm['state']}"
                 + (f" - {llm['detail']}" if llm["detail"] else ""))
        self.say(f"Embedding : {emb['model']} ({'loaded' if emb['loaded'] else emb['detail']})")

    def reset(self, name: str) -> None:
        targets = list(ARMS[1:]) if name in ("", "all") else [resolve(name)]
        if None in targets or targets == ["no_cache"]:
            self.say("Choose all or one of: " + ", ".join(ARMS[1:]))
            return
        removed = sum(self.service.reset(a) for a in targets)
        self.say(f"Emptied {', '.join(targets)}: {removed} stored answers removed.")

    # questions

    def ask(self, question: str, approach: str | None = None, quiet: bool = False):
        approach = approach or self.approach
        try:
            result = self.service.query(question, approach)
        except Unavailable as exc:
            self.say(f"Not available: {exc}")
        except LLMError as exc:  # provider messages can hold account details: type only
            self.say(f"The model call failed ({type(exc.__cause__ or exc).__name__}).")
        except ValueError as exc:
            self.say(f"Rejected: {exc}")
        else:
            if not quiet:
                self.show(result)
            return result
        return None

    def show(self, result: dict) -> None:
        approach = result["approach"]
        threshold = result["threshold"]
        similarity = result["similarity"]
        lat = result["latency_ms"]
        tokens = result["tokens"]
        self.say()
        self.say(f"  Approach : {APPROACHES[approach][0]}"
                 + ("" if threshold is None else f"  (threshold {threshold:.2f})"))
        if result["cache_hit"]:
            detail = "identical question" if similarity is None else (
                f"similarity {similarity:.3f} >= threshold {threshold:.2f}")
            self.say(f"  Result   : CACHE HIT  ({detail})")
            self.say(f"  Matched  : {result['matched_question']!r}")
        else:
            if similarity is None:
                detail = "no stored question matches" if approach != "no_cache" else "no cache is used"
            else:
                detail = f"best similarity {similarity:.3f} < threshold {threshold:.2f}"
            self.say(f"  Result   : CACHE MISS  ({detail}); the model answered")
        self.say(f"  Latency  : {ms(lat['total'])} ms   (embedding {ms(lat['embedding'])}, "
                 f"search {ms(lat['search'])}, model {ms(lat['llm'])})")
        if result["cache_hit"]:
            self.say(f"  Tokens   : none sent to the model; {tokens['reused_input']} in / "
                     f"{tokens['reused_output']} out reused")
        else:
            self.say(f"  Tokens   : {tokens['input']} in / {tokens['output']} out  ({result['model']})")
        if result["cache_hit"]:
            source = "stored answer; whether it was cut off at the token limit is not recorded"
        else:
            source = "generated by the model"
        self.say(f"  Answer   : ({source})")
        if result["truncated"]:
            kept = "" if approach == "no_cache" else "; it is stored in the cache as it is"
            self.say("  Warning  : the model stopped at its token limit (finish reason 'length'), "
                     f"so this answer is cut off{kept}")
        for paragraph in result["answer"].strip().splitlines():
            self.say(textwrap.fill(paragraph, 96, initial_indent="    ", subsequent_indent="    ")
                     if paragraph.strip() else "")
        self.say()

    def compare(self, question: str) -> None:
        if not question:
            self.say("Usage: /compare <question>")
            return
        self.say("Asking all four approaches. Each model call can take a minute on this server.")
        rows = []
        for approach in ARMS:
            if self._info()[approach]["reason"]:
                rows.append((APPROACHES[approach][0], "not available", "-", "-"))
                continue
            result = self.ask(question, approach, quiet=True)
            if result is None:
                rows.append((APPROACHES[approach][0], "failed", "-", "-"))
                continue
            rows.append((
                APPROACHES[approach][0], "HIT" if result["cache_hit"] else "MISS",
                "-" if result["similarity"] is None else f"{result['similarity']:.3f}",
                f"{ms(result['latency_ms']['total'])} ms",
            ))
        self.say(f"  {'Approach':<34}{'Result':<15}{'Similarity':<12}Latency")
        for row in rows:
            self.say(f"  {row[0]:<34}{row[1]:<15}{row[2]:<12}{row[3]}")
        self.say("  (Ask a question, then a paraphrase of it, to see where the approaches differ.)")

    def stats(self) -> None:
        data = self.service.analytics()
        started = self.service.session_started.astimezone().strftime("%H:%M:%S")
        if not data["by_approach"]:
            self.say(f"No questions answered yet in this session (started {started}).")
            return
        self.say(f"  This session only, since {started} (earlier runs are in the request log, "
                 "not counted here).")
        self.say(f"  {'Approach':<34}{'Req':>4}{'Hits':>5}{'Hit rate':>9}{'Mean ms':>12}"
                 f"{'Median ms':>12}{'Model calls':>12}{'Cut off':>8}{'Tokens in/out':>15}")
        for approach, group in data["by_approach"].items():
            self.say(f"  {APPROACHES[approach][0]:<34}{group['requests']:>4}{group['hits']:>5}"
                     f"{group['hit_rate']:>8.0%} {group['latency_ms_mean']:>12,.1f}"
                     f"{group['latency_ms_p50']:>12,.1f}{group['llm_calls']:>12}"
                     f"{'?' if group['truncated_llm_answers'] is None else group['truncated_llm_answers']:>8}"
                     f"{group['input_tokens']:>8}/{group['output_tokens']:<6}")
        self.say("  Live questions have no labels, so incorrect reuse cannot be measured here;")
        self.say("  see /results for the labelled held-out evaluation.")

    def results(self) -> None:
        if not RESULTS_FILE.exists():
            self.say(f"Not packaged on this machine: {RESULTS_FILE}")
            return
        self.say(RESULTS_FILE.read_text(encoding="utf-8"))

    # loop

    def run(self, stdin=sys.stdin) -> None:
        self.banner()
        while True:
            self.out.write(f"[{self.approach}] > ")
            self.out.flush()
            try:
                line = stdin.readline()
            except KeyboardInterrupt:  # Ctrl+C at the prompt: leave cleanly
                self.say("\nInterrupted. Goodbye.")
                return
            if not line:  # end of input (Ctrl+D, Ctrl+Z, or a closed pipe)
                self.say()
                return
            if not line.strip():
                continue
            try:
                if not self.handle(line):
                    return
            except KeyboardInterrupt:  # Ctrl+C during a request: drop it, stay in the demo
                self.say("\nInterrupted; that request was cancelled. Type /quit to exit.")


def main(argv=None, service: CacheService | None = None, stdin=sys.stdin, out=sys.stdout) -> int:
    parser = argparse.ArgumentParser(description="Semantic caching command-line demo")
    parser.add_argument("--approach", default=DEFAULT_APPROACH, help="1-4 or an approach name")
    parser.add_argument("--ask", action="append", metavar="QUESTION",
                        help="ask this question and exit (repeatable)")
    args = parser.parse_args(argv)
    approach = resolve(args.approach)
    if approach is None:
        parser.error("unknown approach: " + args.approach)

    owned = service is None
    if owned:
        settings = Settings()
        configure_logging(settings.log_file, console=False)
        service = CacheService(settings)
        print("Loading the embedding model and checking the LLM...", file=out, flush=True)
        try:
            service.start()
        except KeyboardInterrupt:
            print("Interrupted during start-up.", file=out, flush=True)
            service.stop()
            return 130
    try:
        demo = Demo(service, out)
        demo.approach = approach
        demo._pick_available()
        if args.ask:
            demo.banner()
            for question in args.ask:
                demo.say(f"> {question}")
                demo.ask(question)
        else:
            demo.run(stdin)
    except KeyboardInterrupt:  # Ctrl+C in --ask mode or while the banner is printed
        print("\nInterrupted.", file=out, flush=True)
        return 130
    finally:
        if owned:
            service.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
