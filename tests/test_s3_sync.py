"""S3 transfers against botocore's Stubber: no network, no AWS account."""

import hashlib
import io

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber

from semcache import s3_sync

DATA = b"line\n"
DIGEST = hashlib.sha256(DATA).hexdigest()


@pytest.fixture
def s3():
    client = boto3.client(
        "s3", region_name="us-east-1",
        aws_access_key_id="test", aws_secret_access_key="test",
    )
    with Stubber(client) as stubber:
        yield client, stubber
        stubber.assert_no_pending_responses()


def make(folder, name="calibration/pairs.jsonl", data=DATA):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return name


def test_dry_run_makes_no_call(tmp_path):
    name = make(tmp_path)
    assert s3_sync.upload(None, "b", "p", tmp_path, {name: DIGEST}) == [
        ("would upload", f"p/{name}")
    ]
    assert s3_sync.download(None, "b", "p", tmp_path / "out", {name: DIGEST}) == [
        ("would download", f"p/{name}")
    ]
    assert not (tmp_path / "out").exists()


def test_upload_sends_missing_files_and_skips_identical(tmp_path, s3):
    client, stubber = s3
    name = make(tmp_path)
    stubber.add_client_error("head_object", "404", http_status_code=404)
    stubber.add_response("put_object", {}, {
        "Bucket": "b", "Key": f"p/{name}", "Body": ANY,
        "Metadata": {"sha256": DIGEST}, "ServerSideEncryption": "AES256",
    })
    stubber.add_response("head_object", {"Metadata": {"sha256": DIGEST}})
    for expected in ("uploaded", "unchanged"):
        actions = s3_sync.upload(client, "b", "p", tmp_path, {name: DIGEST}, execute=True)
        assert actions[0][0] == expected


def test_upload_refuses_a_file_that_differs_from_the_manifest(tmp_path):
    name = make(tmp_path, data=b"changed")
    with pytest.raises(s3_sync.SyncError, match="manifest"):
        s3_sync.upload(None, "b", "p", tmp_path, {name: DIGEST}, execute=True)


@pytest.mark.parametrize("data, ok", [(DATA, True), (b"tampered", False)])
def test_download_verifies_the_checksum(tmp_path, s3, data, ok):
    client, stubber = s3
    stubber.add_response("get_object", {"Body": StreamingBody(io.BytesIO(data), len(data))})
    call = lambda: s3_sync.download(  # noqa: E731
        client, "b", "p", tmp_path, {"a/x.jsonl": DIGEST}, execute=True
    )
    if ok:
        assert call() == [("downloaded", "p/a/x.jsonl")]
        assert (tmp_path / "a" / "x.jsonl").read_bytes() == DATA
    else:
        with pytest.raises(s3_sync.SyncError, match="checksum"):
            call()
        assert list((tmp_path / "a").iterdir()) == []


@pytest.mark.parametrize("name", ["../escape.json", "a/../../escape.json", ""])
def test_object_names_cannot_leave_the_folder(tmp_path, name):
    with pytest.raises(s3_sync.SyncError, match="unsafe"):
        s3_sync.download(None, "b", "p", tmp_path / "out", {name: None})


def test_results_exclude_cache_databases(tmp_path):
    for name in ["run/metadata.json", "run/requests.jsonl", "run/cache.db", "run/notes.txt"]:
        make(tmp_path, name)
    assert s3_sync.local_results(tmp_path) == ["run/metadata.json", "run/requests.jsonl"]
