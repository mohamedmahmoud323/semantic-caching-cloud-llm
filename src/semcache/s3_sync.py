"""Copy the prepared dataset and experiment results to and from a private S3 bucket.

Dry run by default: nothing contacts AWS without `execute=True`. Buckets are not created.
Every transferred file is checked against a SHA-256.
"""

import hashlib
import json
from pathlib import Path

RESULT_SUFFIXES = {".json", ".jsonl", ".csv", ".png"}  # never cache databases


class SyncError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def dataset_files(manifest_path: Path) -> dict[str, str]:
    """Relative path -> expected SHA-256, from the committed manifest."""
    return json.loads(Path(manifest_path).read_text(encoding="utf-8"))["files_sha256"]


def local_results(folder: Path) -> list[str]:
    return sorted(
        p.relative_to(folder).as_posix()
        for p in Path(folder).rglob("*")
        if p.is_file() and p.suffix in RESULT_SUFFIXES
    )


def inside(folder: Path, relative: str) -> Path:
    """Refuse object names that would write outside `folder`."""
    root = Path(folder).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or path == root:
        raise SyncError(f"unsafe object name: {relative}")
    return path


def _remote_hash(client, bucket, key) -> str | None:
    from botocore.exceptions import ClientError

    try:
        head = client.head_object(Bucket=bucket, Key=key)
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return None
        raise
    return head.get("Metadata", {}).get("sha256")


def upload(client, bucket, prefix, folder, files: dict[str, str | None], execute=False):
    """`files` maps relative path to the hash it must have (None: whatever it has)."""
    actions = []
    for name, expected in files.items():
        path = inside(folder, name)
        if not path.is_file():
            raise SyncError(f"missing local file: {name}")
        digest = sha256(path)
        if expected and digest != expected:
            raise SyncError(f"{name} does not match the manifest; not uploading")
        key = f"{prefix}/{name}"
        if not execute:
            actions.append(("would upload", key))
        elif _remote_hash(client, bucket, key) == digest:
            actions.append(("unchanged", key))
        else:
            with open(path, "rb") as body:
                client.put_object(
                    Bucket=bucket, Key=key, Body=body, Metadata={"sha256": digest},
                    ServerSideEncryption="AES256",
                )
            actions.append(("uploaded", key))
    return actions


def list_names(client, bucket, prefix) -> list[str]:
    names = []
    for page in client.get_paginator("list_objects_v2").paginate(
        Bucket=bucket, Prefix=f"{prefix}/"
    ):
        names += [item["Key"][len(prefix) + 1:] for item in page.get("Contents", [])]
    return names


def download(client, bucket, prefix, folder, files: dict[str, str | None], execute=False):
    actions = []
    for name, expected in files.items():
        path = inside(folder, name)
        key = f"{prefix}/{name}"
        if not execute:
            actions.append(("would download", key))
            continue
        expected = expected or _remote_hash(client, bucket, key)
        if not expected:
            raise SyncError(f"no checksum recorded for {key}")
        if path.is_file() and sha256(path) == expected:
            actions.append(("unchanged", key))
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".part")
        body = client.get_object(Bucket=bucket, Key=key)["Body"]
        with open(partial, "wb") as handle:
            while chunk := body.read(1 << 20):
                handle.write(chunk)
        if sha256(partial) != expected:
            partial.unlink()
            raise SyncError(f"checksum mismatch for {key}")
        partial.replace(path)
        actions.append(("downloaded", key))
    return actions
