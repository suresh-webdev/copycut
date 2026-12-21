"""Analysis jobs that keep nothing (ADR 0005): upload, analyse, download, delete; owner only;
everything gone after DELETE, "delete my data", or one hour."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from copycut_api.config import Settings, get_settings
from copycut_api.jobs import LocalJobRunner, get_jobs, job_runner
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


# stands in for `python -m copycut_footage.match_job`: the template itself is a valid result
FAKE_MATCH = """
import hashlib, os, pathlib, sys
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
template = pathlib.Path(a["--template"]).read_bytes()
if a.get("--template-revision"):
    assert hashlib.sha256(template).hexdigest() == a["--template-revision"]
pathlib.Path(a["--out"]).write_bytes(template)
if os.environ.get("FAKE_FIT"):  # the match job's fit report, when a test sets one
    pathlib.Path(a["--out"]).with_name("fit.json").write_text(os.environ["FAKE_FIT"])
"""
# stands in for `python -m copycut_media.render_job`
FAKE_RENDER = """
import sys, pathlib
a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
assert pathlib.Path(a["--project"]).is_file()
pathlib.Path(a["--out"]).write_bytes(b"audio-mp4" if a.get("--soundtrack") else b"mp4")
"""
FAKE_PREVIEW_RENDER = """
import sys, pathlib
assert sys.argv[-1] == "--preview"
a = dict(zip(sys.argv[1:-1:2], sys.argv[2:-1:2]))
assert pathlib.Path(a["--project"]).is_file()
out = pathlib.Path(a["--out"])
assert out.suffix == ".mp4"
out.write_bytes(b"audio-preview" if a.get("--soundtrack") else b"preview")
"""
REPO = Path(__file__).resolve().parents[3]


class Clock:
    now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def env(tmp_path: Path) -> Iterator[tuple[TestClient, LocalJobRunner, Clock]]:
    clock = Clock()
    commands = {
        "analysis": [sys.executable, "-c", FAKE],
        "match": [sys.executable, "-c", FAKE_MATCH],
        "render": [sys.executable, "-c", FAKE_RENDER],
        "preview_render": [sys.executable, "-c", FAKE_PREVIEW_RENDER],
    }
    runner = LocalJobRunner(tmp_path, 3600, commands, clock)
    settings = Settings(
        env="dev", dev_auth=True, max_transfer_bytes=1000, templates_dir=REPO / "templates"
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[job_runner] = lambda: runner
    store = InMemoryProjectStore()  # one store for the whole test
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app), runner, clock
    app.dependency_overrides.clear()


def _wait(client: TestClient, job: str, headers: dict[str, str]) -> str:
    for _ in range(200):
        state: str = client.get(f"/v1/analysis/{job}", headers=headers).json()["status"]
        if state not in {"running", "awaiting_upload"}:
            return state
        time.sleep(0.05)
    raise AssertionError("analysis never finished")


def test_upload_analyse_download_then_nothing_is_left(
    env: tuple[TestClient, LocalJobRunner, Clock], tmp_path: Path
) -> None:
    client, _, _ = env
    made = client.post("/v1/analysis", headers=ALICE).json()
    job = made["jobId"]
    assert made["status"] == "awaiting_upload" and made["upload"]["method"] == "PUT"
    r = client.put(made["upload"]["url"], headers=ALICE, content=b"proxy")
    assert r.status_code == 200
    assert _wait(client, job, ALICE) == "ready"
    assert not (tmp_path / job / "upload").exists()  # the clip goes as soon as it is analysed
    z = client.get(f"/v1/analysis/{job}/profile", headers=ALICE)
    assert z.status_code == 200 and z.headers["cache-control"] == "no-store"
    assert zipfile.ZipFile(io.BytesIO(z.content)).namelist() == ["abc/profile.json"]
    assert client.delete(f"/v1/analysis/{job}", headers=ALICE).status_code == 204
    assert not (tmp_path / job).exists()
    assert client.get(f"/v1/analysis/{job}", headers=ALICE).status_code == 404


def test_jobs_are_owner_only(env: tuple[TestClient, LocalJobRunner, Clock]) -> None:
    client, _, _ = env
    job = client.post("/v1/analysis", headers=ALICE).json()["jobId"]
    assert client.get(f"/v1/analysis/{job}", headers=BOB).status_code == 404
    assert client.put(f"/dev/transfers/{job}", headers=BOB, content=b"x").status_code == 404
    assert client.get(f"/v1/analysis/{job}/profile", headers=BOB).status_code == 404
    assert client.delete(f"/v1/analysis/{job}", headers=BOB).status_code == 404
    assert client.get(f"/v1/analysis/{job}", headers=ALICE).status_code == 200


def test_everything_goes_after_an_hour_whatever_its_state(
    env: tuple[TestClient, LocalJobRunner, Clock], tmp_path: Path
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
    env: tuple[TestClient, LocalJobRunner, Clock], tmp_path: Path
) -> None:
    client, _, _ = env
    job = client.post("/v1/analysis", headers=ALICE).json()["jobId"]
    client.put(f"/dev/transfers/{job}", headers=ALICE, content=b"bad")
    assert _wait(client, job, ALICE) == "failed"
    assert not (tmp_path / job / "upload").exists()
    assert client.get(f"/v1/analysis/{job}/profile", headers=ALICE).status_code == 409


def test_uploads_are_capped_and_need_a_length(
    env: tuple[TestClient, LocalJobRunner, Clock],
) -> None:
    client, _, _ = env
    job = client.post("/v1/analysis", headers=ALICE).json()["jobId"]
    big = client.put(f"/dev/transfers/{job}", headers=ALICE, content=b"x" * 1001)
    assert big.status_code == 413
    chunked = client.put(f"/dev/transfers/{job}", headers=ALICE, content=iter([b"x"]))
    assert chunked.status_code == 411  # no length: the cap could not be checked


def test_delete_my_data_removes_analysis_jobs(
    env: tuple[TestClient, LocalJobRunner, Clock], tmp_path: Path
) -> None:
    client, _, _ = env
    job = client.post("/v1/analysis", headers=ALICE).json()["jobId"]
    assert client.delete("/v1/me/data", headers=ALICE).status_code == 202
    assert not (tmp_path / job).exists()


def test_off_outside_dev_and_ttl_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    assert job_runner(Settings(env="prod")) is None
    with pytest.raises(Exception, match="not found"):
        get_jobs(None)
    monkeypatch.setenv("COPYCUT_API_JOB_TTL_S", "7200")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="job_ttl_s"):
            get_settings()
    finally:
        get_settings.cache_clear()


def test_templates_are_listed(env: tuple[TestClient, LocalJobRunner, Clock]) -> None:
    client, _, _ = env
    listed = client.get("/v1/templates", headers=ALICE).json()
    himachal = next(t for t in listed if t["id"] == "himachal_v1")
    assert (himachal["width"], himachal["height"]) == (1080, 1920) and himachal["slots"] > 0


@pytest.mark.parametrize("template_id", ["../CLAUDE", "nope", "himachal_v1.json", ""])
def test_only_published_templates_can_be_matched(
    env: tuple[TestClient, LocalJobRunner, Clock], template_id: str
) -> None:
    client, _, _ = env
    r = client.post("/v1/match", headers=ALICE, json={"templateId": template_id})
    assert r.status_code == 404


def test_a_match_becomes_the_users_project_and_leaves_nothing(
    env: tuple[TestClient, LocalJobRunner, Clock], tmp_path: Path
) -> None:
    client, _, _ = env
    made = client.post("/v1/match", headers=ALICE, json={"templateId": "himachal_v1"}).json()
    job = made["jobId"]
    assert client.get(f"/v1/match/{job}", headers=BOB).status_code == 404
    client.put(made["upload"]["url"], headers=ALICE, content=b"profiles-bundle")
    for _ in range(200):
        state = client.get(f"/v1/match/{job}", headers=ALICE).json()
        if state["status"] not in {"running", "awaiting_upload", "ready"}:
            break
        time.sleep(0.05)
    assert state["status"] == "done" and not (tmp_path / job).exists()
    project = client.get(f"/v1/projects/{state['projectId']}", headers=ALICE)
    assert project.status_code == 200
    assert client.get(f"/v1/projects/{state['projectId']}", headers=BOB).status_code == 404
    assert client.get(f"/v1/match/{job}", headers=ALICE).status_code == 404  # job is gone


def test_footage_that_does_not_fit_makes_no_project(
    env: tuple[TestClient, LocalJobRunner, Clock], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, _ = env
    unfit = {"ok": False, "percent": 40, "needPercent": 80, "suitable": 2, "shots": 5}
    monkeypatch.setenv("FAKE_FIT", json.dumps(unfit))
    made = client.post("/v1/match", headers=ALICE, json={"templateId": "himachal_v1"}).json()
    client.put(made["upload"]["url"], headers=ALICE, content=b"profiles-bundle")
    for _ in range(200):
        state = client.get(f"/v1/match/{made['jobId']}", headers=ALICE).json()
        if state["status"] not in {"running", "awaiting_upload", "ready"}:
            break
        time.sleep(0.05)
    assert state["status"] == "unsuitable" and state["fit"] == unfit
    assert "projectId" not in state and not (tmp_path / made["jobId"]).exists()


def test_a_render_uses_the_uploaded_pieces_and_leaves_nothing(
    env: tuple[TestClient, LocalJobRunner, Clock], tmp_path: Path
) -> None:
    client, _, _ = env
    template = json.loads((REPO / "templates/himachal_v1.json").read_text())
    pid = client.post("/v1/projects", headers=ALICE, json=template).json()["id"]
    assert client.post(f"/v1/projects/{pid}/render", headers=BOB).status_code == 404
    made = client.post(f"/v1/projects/{pid}/render", headers=ALICE).json()
    job = made["jobId"]
    assert client.get(f"/v1/render/{job}", headers=BOB).status_code == 404
    client.put(made["upload"]["url"], headers=ALICE, content=b"pieces")
    assert _wait_render(client, job) == "ready"
    assert not (tmp_path / job / "upload").exists()  # the pieces go as soon as it rendered
    assert not (tmp_path / job / "project.json").exists()
    video = client.get(f"/v1/render/{job}/video", headers=ALICE)
    assert video.status_code == 200 and video.content == b"mp4"
    assert client.get(f"/v1/render/{job}/video", headers=BOB).status_code == 404
    assert client.delete(f"/v1/render/{job}", headers=ALICE).status_code == 204
    assert not (tmp_path / job).exists()


def _wait_render(client: TestClient, job: str) -> str:
    for _ in range(200):
        state: str = client.get(f"/v1/render/{job}", headers=ALICE).json()["status"]
        if state not in {"running", "awaiting_upload"}:
            return state
        time.sleep(0.05)
    raise AssertionError("render never finished")


def test_an_unexpected_error_fails_the_job_instead_of_hanging(tmp_path: Path) -> None:
    """A job whose kind has no command (any bug in the worker) ends as failed, files gone."""
    runner = LocalJobRunner(tmp_path, 3600, {}, Clock())
    job = runner.create("alice", "render", tmp_path, {"a": 1})
    runner.upload_path(job).write_bytes(b"pieces")
    runner.start(job)
    for _ in range(100):
        got = runner.get("alice", job.id)
        if got is not None and got.status == "failed":
            break
        time.sleep(0.02)
    assert got is not None and got.status == "failed"
    assert not (tmp_path / job.id / "upload").exists()
    assert not (tmp_path / job.id / "project.json").exists()


def test_preview_render_is_version_pinned_owner_only_and_not_an_export(
    env: tuple[TestClient, LocalJobRunner, Clock], tmp_path: Path
) -> None:
    client, _, _ = env
    template = json.loads((REPO / "templates/himachal_v1.json").read_text())
    project = client.post(
        "/v1/projects", headers=ALICE, json={**template, "kind": "project"}
    ).json()
    pid = project["id"]
    root = f"/dev/projects/{pid}/preview-render"
    version = project["version"]
    assert client.post(root, headers=ALICE).status_code == 422
    assert client.post(f"{root}?version={version}", headers=BOB).status_code == 404
    assert client.post(f"{root}?version={version + 1}", headers=ALICE).status_code == 409
    assert not list(tmp_path.iterdir())
    made = client.post(f"{root}?version={version}", headers=ALICE)
    assert made.status_code == 201
    data = made.json()
    assert data["status"] == "awaiting_upload" and data["projectVersion"] == version
    job = data["jobId"]
    path = f"/dev/preview-render/{job}"
    assert client.get(f"{path}/video", headers=ALICE).status_code == 409
    assert client.get(path, headers=BOB).status_code == 404
    assert client.put(data["upload"]["url"], headers=BOB, content=b"pieces").status_code == 404
    assert client.get(f"/v1/render/{job}/video", headers=ALICE).status_code == 404

    edited = client.post(
        f"/v1/projects/{pid}/operations",
        headers=ALICE,
        json={"op": "edit_text", "layerId": "title_main", "text": "GOA"},
    )
    assert edited.status_code == 200 and edited.json()["version"] == version + 1
    assert client.post(f"{root}?version={version}", headers=ALICE).status_code == 409
    snapshot = json.loads((tmp_path / job / "project.json").read_text())
    assert snapshot == project["project"]
    assert client.put(data["upload"]["url"], headers=ALICE, content=b"pieces").status_code == 200
    for _ in range(200):
        result = client.get(path, headers=ALICE).json()
        if result["status"] in {"ready", "failed"}:
            break
        time.sleep(0.05)
    assert result == {"jobId": job, "status": "ready", "projectVersion": version}
    assert [p.name for p in (tmp_path / job).iterdir()] == ["preview.mp4"]
    assert client.get(f"{path}/video", headers=BOB).status_code == 404
    video = client.get(f"{path}/video", headers=ALICE)
    assert video.status_code == 200 and video.content == b"preview"
    assert video.headers["Cache-Control"] == "no-store"
    assert client.delete(path, headers=BOB).status_code == 404
    assert client.delete(path, headers=ALICE).status_code == 204
    assert not (tmp_path / job).exists()


def test_get_project_snapshot_keeps_document_and_version_together() -> None:
    store = InMemoryProjectStore()
    first = store.create("alice", {"value": "before"})
    snapshot = store.get(first.id)
    assert snapshot is not None
    store.update(first.id, {"value": "after"}, keep=10)
    assert snapshot.version == 1 and snapshot.doc["value"] == "before"


def test_approved_soundtrack_is_pinned_to_the_matched_revision(
    env: tuple[TestClient, LocalJobRunner, Clock], tmp_path: Path
) -> None:
    client, runner, _ = env
    settings = app.dependency_overrides[get_settings]()
    settings.templates_dir = tmp_path / "templates"
    settings.templates_dir.mkdir()
    settings.dev_soundtracks_dir = tmp_path / "soundtracks"
    settings.dev_soundtracks_dir.mkdir()
    template = settings.templates_dir / "himachal_v1.json"
    original = (REPO / "templates/himachal_v1.json").read_bytes()
    template.write_bytes(original)
    revision = hashlib.sha256(original).hexdigest()
    approved = settings.dev_soundtracks_dir / f"{revision}.m4a"
    approved.touch()

    def start_match() -> dict[str, Any]:
        response = client.post(
            "/v1/match", headers=ALICE, json={"templateId": "himachal_v1", "soundtrack": "other"}
        )
        assert response.status_code == 201 and str(approved) not in response.text
        return response.json()

    def finish(made: dict[str, Any]) -> dict[str, Any]:
        client.put(made["upload"]["url"], headers=ALICE, content=b"profiles")
        for _ in range(100):
            state = client.get(f"/v1/match/{made['jobId']}", headers=ALICE).json()
            if state["status"] not in {"running", "awaiting_upload"}:
                return state
            time.sleep(0.02)
        raise AssertionError("match unfinished")

    stale = start_match()
    template.write_bytes(original + b" ")
    assert finish(stale)["status"] == "failed"
    silent = runner.get("alice", start_match()["jobId"])
    assert silent is not None and silent.soundtrack is None
    template.write_bytes(original)
    matched = finish(start_match())
    assert matched["status"] == "done"
    template.write_bytes(original + b" ")  # does not alter an existing project's selection
    pid = matched["projectId"]
    doc = client.get(f"/v1/projects/{pid}", headers=ALICE)
    assert str(approved) not in doc.text
    for route in (f"/v1/projects/{pid}/render", f"/dev/projects/{pid}/preview-render?version=1"):
        result = client.post(route, headers=ALICE)
        assert result.status_code == 201 and str(approved) not in result.text
        job = runner.get("alice", result.json()["jobId"])
        assert job is not None and job.soundtrack == approved

        assert (
            client.put(result.json()["upload"]["url"], headers=ALICE, content=b"clips").status_code
            == 200
        )
        for _ in range(100):
            current = runner.get("alice", job.id)
            if current is not None and current.status == "ready":
                break
            time.sleep(0.02)
        else:
            raise AssertionError("renderer did not receive the track")
        endpoint = "dev/preview-render" if job.kind == "preview_render" else "v1/render"
        video = client.get(f"/{endpoint}/{job.id}/video", headers=ALICE)
        assert video.content == (b"audio-preview" if job.kind == "preview_render" else b"audio-mp4")
