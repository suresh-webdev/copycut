"""Analysis jobs that keep nothing (ADR 0005): upload, analyse, download, delete; owner only;
everything gone after DELETE, "delete my data", or one hour."""

from __future__ import annotations

import io
import os
import sys
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from copycut_api.config import Settings, get_settings
from copycut_api.jobs import LocalAnalysisRunner, analysis_runner, get_analysis
from copycut_api.main import app, get_store
from copycut_api.store import InMemoryProjectStore

ALICE = {"Authorization": "Bearer dev:alice"}
BOB = {"Authorization": "Bearer dev:bob"}
# stands in for `python -m copycut_footage.analyse` (no models in API tests)
FAKE = """
import sys, pathlib
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
if pathlib.Path(a["--video"]).read_bytes() == b"bad": sys.exit(1)
out = pathlib.Path(a["--out"]) / "abc"; out.mkdir(parents=True)
(out / "profile.json").write_text("{}")
"""


class Clock:
    now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def env(tmp_path: Path) -> Iterator[tuple[TestClient, LocalAnalysisRunner, Clock]]:
    clock = Clock()
    runner = LocalAnalysisRunner(tmp_path, 3600, [sys.executable, "-c", FAKE], clock)
    settings = Settings(env="dev", dev_auth=True, max_transfer_bytes=1000)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[analysis_runner] = lambda: runner
    app.dependency_overrides[get_store] = InMemoryProjectStore
    yield TestClient(app), runner, clock
    app.dependency_overrides.clear()


def _wait(client: TestClient, job: str, headers: dict[str, str]) -> str:
    for _ in range(200):
        state: str = client.get(f"/v1/analysis/{job}", headers=headers).json()["status"]
        if state not in {"analysing", "awaiting_upload"}:
            return state
        time.sleep(0.05)
    raise AssertionError("analysis never finished")


def test_upload_analyse_download_then_nothing_is_left(
    env: tuple[TestClient, LocalAnalysisRunner, Clock], tmp_path: Path
) -> None:
    client, _, _ = env
    made = client.post("/v1/analysis", headers=ALICE).json()
    job = made["jobId"]
    assert made["status"] == "awaiting_upload" and made["upload"]["method"] == "PUT"
    r = client.put(made["upload"]["url"], headers=ALICE, content=b"proxy")
    assert r.status_code == 200
    assert _wait(client, job, ALICE) == "ready"
    assert not (tmp_path / job / "proxy.mp4").exists()  # the clip goes as soon as it is analysed
    z = client.get(f"/v1/analysis/{job}/profile", headers=ALICE)
    assert z.status_code == 200 and z.headers["cache-control"] == "no-store"
    assert zipfile.ZipFile(io.BytesIO(z.content)).namelist() == ["abc/profile.json"]
    assert client.delete(f"/v1/analysis/{job}", headers=ALICE).status_code == 204
    assert not (tmp_path / job).exists()
    assert client.get(f"/v1/analysis/{job}", headers=ALICE).status_code == 404


def test_jobs_are_owner_only(env: tuple[TestClient, LocalAnalysisRunner, Clock]) -> None:
    client, _, _ = env
    job = client.post("/v1/analysis", headers=ALICE).json()["jobId"]
    assert client.get(f"/v1/analysis/{job}", headers=BOB).status_code == 404
    assert client.put(f"/dev/transfers/{job}", headers=BOB, content=b"x").status_code == 404
    assert client.get(f"/v1/analysis/{job}/profile", headers=BOB).status_code == 404
    assert client.delete(f"/v1/analysis/{job}", headers=BOB).status_code == 404
    assert client.get(f"/v1/analysis/{job}", headers=ALICE).status_code == 200


def test_everything_goes_after_an_hour_whatever_its_state(
    env: tuple[TestClient, LocalAnalysisRunner, Clock], tmp_path: Path
) -> None:
    client, runner, clock = env
    waiting = client.post("/v1/analysis", headers=ALICE).json()["jobId"]
    done = client.post("/v1/analysis", headers=ALICE).json()["jobId"]
    client.put(f"/dev/transfers/{done}", headers=ALICE, content=b"proxy")
    assert _wait(client, done, ALICE) == "ready"  # ready but never downloaded
    (tmp_path / "orphan").mkdir()  # left by a restart
    clock.now += 3601
    os.utime(tmp_path / "orphan", (clock.now - 3601, clock.now - 3601))
    assert runner.sweep() == 3
    assert list(tmp_path.iterdir()) == []
    for job in (waiting, done):
        assert client.get(f"/v1/analysis/{job}", headers=ALICE).status_code == 404


def test_a_failed_analysis_still_deletes_the_clip(
    env: tuple[TestClient, LocalAnalysisRunner, Clock], tmp_path: Path
) -> None:
    client, _, _ = env
    job = client.post("/v1/analysis", headers=ALICE).json()["jobId"]
    client.put(f"/dev/transfers/{job}", headers=ALICE, content=b"bad")
    assert _wait(client, job, ALICE) == "failed"
    assert not (tmp_path / job / "proxy.mp4").exists()
    assert client.get(f"/v1/analysis/{job}/profile", headers=ALICE).status_code == 409


def test_uploads_are_capped_and_need_a_length(
    env: tuple[TestClient, LocalAnalysisRunner, Clock],
) -> None:
    client, _, _ = env
    job = client.post("/v1/analysis", headers=ALICE).json()["jobId"]
    big = client.put(f"/dev/transfers/{job}", headers=ALICE, content=b"x" * 1001)
    assert big.status_code == 413
    chunked = client.put(f"/dev/transfers/{job}", headers=ALICE, content=iter([b"x"]))
    assert chunked.status_code == 411  # no length: the cap could not be checked


def test_delete_my_data_removes_analysis_jobs(
    env: tuple[TestClient, LocalAnalysisRunner, Clock], tmp_path: Path
) -> None:
    client, _, _ = env
    job = client.post("/v1/analysis", headers=ALICE).json()["jobId"]
    assert client.delete("/v1/me/data", headers=ALICE).status_code == 202
    assert not (tmp_path / job).exists()


def test_off_outside_dev_and_ttl_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    assert analysis_runner(Settings(env="prod")) is None
    with pytest.raises(Exception, match="not found"):
        get_analysis(None)
    monkeypatch.setenv("COPYCUT_API_JOB_TTL_S", "7200")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="job_ttl_s"):
            get_settings()
    finally:
        get_settings.cache_clear()
