from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from copycut_api.config import Settings, get_settings
from copycut_api.export import ExportState, LocalExportRunner
from copycut_api.main import app, get_export, get_preview, get_store
from copycut_api.preview import PreviewState
from copycut_api.store import InMemoryProjectStore

REPO = Path(__file__).resolve().parents[3]
TEMPLATE: dict[str, Any] = json.loads((REPO / "templates/himachal_v1.json").read_text())

ALICE = {"Authorization": "Bearer dev:alice"}
BOB = {"Authorization": "Bearer dev:bob"}


@pytest.fixture
def client() -> Iterator[TestClient]:
    store = InMemoryProjectStore()
    app.dependency_overrides[get_settings] = lambda: Settings(env="dev", dev_auth=True)
    app.dependency_overrides[get_store] = lambda: store
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health_is_public(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nope"}])
def test_auth_required(client: TestClient, headers: dict[str, str]) -> None:
    assert client.get("/v1/projects", headers=headers).status_code == 401


def test_auth_fails_closed_without_dev_auth() -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(env="dev", dev_auth=False)
    try:
        assert TestClient(app).get("/v1/projects", headers=ALICE).status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_dev_auth_refused_outside_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COPYCUT_API_ENV", "prod")
    monkeypatch.setenv("COPYCUT_API_DEV_AUTH", "true")
    get_settings.cache_clear()
    with pytest.raises(RuntimeError):
        get_settings()
    get_settings.cache_clear()


def test_a_created_project_is_stored_with_edits_as_presets(client: TestClient) -> None:
    r = client.post("/v1/projects", json=TEMPLATE, headers=ALICE)  # a 1.0 document
    assert r.json()["project"]["schemaVersion"] == "1.1"  # ADR 0003


def test_create_and_get(client: TestClient) -> None:
    r = client.post("/v1/projects", json=TEMPLATE, headers=ALICE)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    got = client.get(f"/v1/projects/{pid}", headers=ALICE)
    assert got.status_code == 200
    assert got.json()["project"]["id"] == pid


def test_invalid_project_rejected(client: TestClient) -> None:
    bad = {**TEMPLATE, "layers": [{**TEMPLATE["layers"][0], "endMs": 999_999}]}
    r = client.post("/v1/projects", json=bad, headers=ALICE)
    assert r.status_code == 422
    assert r.json()["detail"][0]["code"] == "LAYER_TIME"


def test_idor_other_user_gets_404(client: TestClient) -> None:
    pid = client.post("/v1/projects", json=TEMPLATE, headers=ALICE).json()["id"]
    assert client.get(f"/v1/projects/{pid}", headers=BOB).status_code == 404
    assert client.get("/v1/projects", headers=BOB).json()["items"] == []


def test_delete_my_data(client: TestClient) -> None:
    pid = client.post("/v1/projects", json=TEMPLATE, headers=ALICE).json()["id"]
    client.post("/v1/projects", json=TEMPLATE, headers=BOB)
    r = client.delete("/v1/me/data", headers=ALICE)
    assert r.json()["deletedProjects"] == 1
    assert client.get(f"/v1/projects/{pid}", headers=ALICE).status_code == 404
    assert len(client.get("/v1/projects", headers=BOB).json()["items"]) == 1


def _project() -> dict[str, Any]:
    """A project (not a template): same layers, slots still empty."""
    return {**TEMPLATE, "kind": "project"}


def test_operation_applies_and_undo_restores(client: TestClient) -> None:
    pid = client.post("/v1/projects", json=_project(), headers=ALICE).json()["id"]
    op = {"op": "edit_text", "layerId": "title_main", "text": "GOA"}
    r = client.post(f"/v1/projects/{pid}/operations", json=op, headers=ALICE)
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 2
    texts = {la["id"]: la.get("text") for la in r.json()["project"]["layers"]}
    assert texts["title_main"] == "GOA"

    r = client.post(f"/v1/projects/{pid}/undo", headers=ALICE)
    assert r.status_code == 200 and r.json()["canUndo"] is False
    texts = {la["id"]: la.get("text") for la in r.json()["project"]["layers"]}
    assert texts["title_main"] == "HIMACHAL"
    assert client.post(f"/v1/projects/{pid}/undo", headers=ALICE).status_code == 409


def test_canvas_cannot_be_changed(client: TestClient) -> None:
    pid = client.post("/v1/projects", json=_project(), headers=ALICE).json()["id"]
    op = {"op": "set_output_format", "format": "landscape"}
    response = client.post(f"/v1/projects/{pid}/operations", json=op, headers=ALICE)
    assert response.status_code == 422


def test_bad_operation_is_rejected_and_changes_nothing(client: TestClient) -> None:
    pid = client.post("/v1/projects", json=_project(), headers=ALICE).json()["id"]
    for op in (
        {"op": "explode"},
        {"op": "edit_text", "layerId": "nope", "text": "x"},
        # asset does not exist in the project: fails validation, not the operation itself
        {"op": "swap_source", "layerId": "hero", "assetId": "ghost", "inMs": 0},
    ):
        r = client.post(f"/v1/projects/{pid}/operations", json=op, headers=ALICE)
        assert r.status_code == 422, r.text
    assert client.get(f"/v1/projects/{pid}", headers=ALICE).json()["version"] == 1


def test_operations_and_undo_are_owner_only(client: TestClient) -> None:
    pid = client.post("/v1/projects", json=_project(), headers=ALICE).json()["id"]
    op = {"op": "edit_text", "layerId": "title_main", "text": "mine now"}
    assert client.post(f"/v1/projects/{pid}/operations", json=op, headers=BOB).status_code == 404
    assert client.post(f"/v1/projects/{pid}/undo", headers=BOB).status_code == 404
    assert client.post(f"/v1/projects/{pid}/operations", json=op).status_code == 401


def test_templates_cannot_be_edited_through_the_api(client: TestClient) -> None:
    pid = client.post("/v1/projects", json=TEMPLATE, headers=ALICE).json()["id"]
    op = {"op": "edit_text", "layerId": "title_main", "text": "x"}
    assert client.post(f"/v1/projects/{pid}/operations", json=op, headers=ALICE).status_code == 422


def _project_with_footage() -> dict[str, Any]:
    """One clip of footage, used by feat_01 only (timing ops work on empty slots too)."""
    doc = copy.deepcopy(_project())
    doc["assets"] = [{"id": "clip", "kind": "video", "durationMs": 60_000}]
    feat = next(la for la in doc["layers"] if la["id"] == "feat_01")
    feat["slot"]["source"] = {"assetId": "clip", "inMs": 0, "outMs": 867}
    return doc


NEW_OPERATIONS = [
    {"op": "snap_to_beat", "layerId": "feat_01"},
    {"op": "reorder_slots", "layerIds": ["feat_02", "feat_01"]},
    {"op": "add_clip", "assetId": "clip", "inMs": 0, "outMs": 2000},
    {"op": "set_color_strength", "layerId": "all", "strength": 0.5},
    {"op": "use_template_section", "section": "intro_strips"},
]


@pytest.mark.parametrize("op", NEW_OPERATIONS, ids=lambda op: op["op"])
def test_new_operations_apply_and_undo_restores(client: TestClient, op: dict[str, Any]) -> None:
    created = client.post("/v1/projects", json=_project_with_footage(), headers=ALICE).json()
    pid = created["id"]
    r = client.post(f"/v1/projects/{pid}/operations", json=op, headers=ALICE)
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 2 and r.json()["project"] != created["project"]
    r = client.post(f"/v1/projects/{pid}/undo", headers=ALICE)
    assert r.status_code == 200
    assert r.json()["project"] == created["project"]


@pytest.mark.parametrize("op", NEW_OPERATIONS, ids=lambda op: op["op"])
def test_new_operations_are_owner_only(client: TestClient, op: dict[str, Any]) -> None:
    pid = client.post("/v1/projects", json=_project_with_footage(), headers=ALICE).json()["id"]
    assert client.post(f"/v1/projects/{pid}/operations", json=op, headers=BOB).status_code == 404
    assert client.post(f"/v1/projects/{pid}/operations", json=op).status_code == 401
    assert client.get(f"/v1/projects/{pid}", headers=ALICE).json()["version"] == 1


@pytest.mark.parametrize(
    ("op", "code"),
    [
        ({"op": "snap_to_beat", "layerId": "hero"}, "NO_NEXT_CLIP"),
        ({"op": "reorder_slots", "layerIds": ["feat_01"]}, "BAD_OPERATION"),
        ({"op": "add_clip", "assetId": "clip", "inMs": 0, "outMs": 99_000}, "CONTINUITY"),
        ({"op": "set_color_strength", "layerId": "all", "strength": 3}, "OUT_OF_RANGE"),
        ({"op": "use_template_section", "section": "nope"}, "UNKNOWN_SECTION"),
    ],
)
def test_new_operations_reject_bad_input(client: TestClient, op: dict[str, Any], code: str) -> None:
    pid = client.post("/v1/projects", json=_project_with_footage(), headers=ALICE).json()["id"]
    r = client.post(f"/v1/projects/{pid}/operations", json=op, headers=ALICE)
    assert r.status_code == 422
    assert r.json()["detail"][0]["code"] == code
    assert client.get(f"/v1/projects/{pid}", headers=ALICE).json()["version"] == 1


class FakePreview:
    """Stands in for the render worker: finishes instantly, records what was asked."""

    def __init__(self, video: Path) -> None:
        self.video_path = video
        self.requested: list[tuple[str, int]] = []
        self.forgotten: list[str] = []

    def request(self, project_id: str, version: int, doc: dict[str, Any]) -> PreviewState:
        self.requested.append((project_id, version))
        return PreviewState(version, "rendering", None)

    def state(self, project_id: str) -> PreviewState | None:
        mine = [v for p, v in self.requested if p == project_id]
        return PreviewState(mine[-1], "ready", mine[-1]) if mine else None

    def video(self, project_id: str) -> Path | None:
        return self.video_path if any(p == project_id for p, _ in self.requested) else None

    def forget(self, project_ids: list[str]) -> None:
        self.forgotten += project_ids


@pytest.fixture
def preview(client: TestClient, tmp_path: Path) -> FakePreview:
    video = tmp_path / "preview.mp4"
    video.write_bytes(b"not really a video")
    fake = FakePreview(video)
    app.dependency_overrides[get_preview] = lambda: fake
    return fake


def test_preview_is_off_unless_configured(client: TestClient) -> None:
    pid = client.post("/v1/projects", json=_project(), headers=ALICE).json()["id"]
    assert client.post(f"/v1/projects/{pid}/preview", headers=ALICE).status_code == 404
    assert client.get("/dev/editor").status_code == 404
    assert client.get("/dev/sample-project", headers=ALICE).status_code == 404


def test_preview_follows_the_project_version(client: TestClient, preview: FakePreview) -> None:
    pid = client.post("/v1/projects", json=_project(), headers=ALICE).json()["id"]
    assert client.get(f"/v1/projects/{pid}/preview", headers=ALICE).json()["status"] == "none"

    r = client.post(f"/v1/projects/{pid}/preview", headers=ALICE)
    assert r.status_code == 202 and r.json()["status"] == "rendering"
    op = {"op": "edit_text", "layerId": "title_main", "text": "GOA"}
    client.post(f"/v1/projects/{pid}/operations", json=op, headers=ALICE)
    client.post(f"/v1/projects/{pid}/preview", headers=ALICE)
    assert preview.requested == [(pid, 1), (pid, 2)]

    state = client.get(f"/v1/projects/{pid}/preview", headers=ALICE).json()
    assert (state["projectVersion"], state["readyVersion"]) == (2, 2)
    video = client.get(f"/v1/projects/{pid}/preview/video", headers=ALICE)
    assert video.status_code == 200 and video.headers["content-type"] == "video/mp4"


def test_preview_is_owner_only(client: TestClient, preview: FakePreview) -> None:
    pid = client.post("/v1/projects", json=_project(), headers=ALICE).json()["id"]
    client.post(f"/v1/projects/{pid}/preview", headers=ALICE)
    for path in ("preview", "preview/video"):
        assert client.get(f"/v1/projects/{pid}/{path}", headers=BOB).status_code == 404
        assert client.get(f"/v1/projects/{pid}/{path}").status_code == 401
    assert client.post(f"/v1/projects/{pid}/preview", headers=BOB).status_code == 404


class FakeExport:
    def __init__(self, video: Path) -> None:
        self.video_path = video
        self.requested: list[tuple[str, int]] = []

    def request(self, project_id: str, version: int, doc: dict[str, Any]) -> ExportState:
        self.requested.append((project_id, version))
        return ExportState(version, "rendering")

    def state(self, project_id: str) -> ExportState | None:
        mine = [version for pid, version in self.requested if pid == project_id]
        return ExportState(mine[-1], "ready") if mine else None

    def video(self, project_id: str) -> Path | None:
        return self.video_path if any(pid == project_id for pid, _ in self.requested) else None

    def forget(self, project_ids: list[str]) -> None:
        pass


@pytest.fixture
def export(client: TestClient, tmp_path: Path) -> FakeExport:
    video = tmp_path / "export.mp4"
    video.write_bytes(b"not really a video")
    fake = FakeExport(video)
    app.dependency_overrides[get_export] = lambda: fake
    return fake


def test_export_job_and_download(client: TestClient, export: FakeExport) -> None:
    pid = client.post("/v1/projects", json=_project(), headers=ALICE).json()["id"]
    queued = client.post(f"/v1/projects/{pid}/export", headers=ALICE)
    assert queued.status_code == 202 and queued.json()["status"] == "rendering"
    assert client.get(f"/v1/projects/{pid}/export", headers=ALICE).json()["status"] == "ready"
    video = client.get(f"/v1/projects/{pid}/export/video", headers=ALICE)
    assert video.status_code == 200 and video.headers["content-type"] == "video/mp4"


def test_export_is_owner_only(client: TestClient, export: FakeExport) -> None:
    pid = client.post("/v1/projects", json=_project(), headers=ALICE).json()["id"]
    client.post(f"/v1/projects/{pid}/export", headers=ALICE)
    for path in ("export", "export/video"):
        assert client.get(f"/v1/projects/{pid}/{path}", headers=BOB).status_code == 404
        assert client.get(f"/v1/projects/{pid}/{path}").status_code == 401
    assert client.post(f"/v1/projects/{pid}/export", headers=BOB).status_code == 404
    assert client.post(f"/v1/projects/{pid}/export").status_code == 401


def _fake_render(runner: LocalExportRunner, during: Any = None) -> Any:
    def run(cmd: list[str], **_: Any) -> None:
        Path(cmd[cmd.index("--out") + 1]).write_bytes(b"mp4")
        if during is not None:
            during()

    return run


def test_local_export_publishes_finished_render(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = LocalExportRunner(tmp_path, tmp_path, tmp_path / "out")
    monkeypatch.setattr("copycut_api.export.subprocess.run", _fake_render(runner))
    runner._states["p1"] = ExportState(1, "rendering")
    runner._render("p1", 1, {})
    assert runner.state("p1") == ExportState(1, "ready")
    assert runner.video("p1") is not None


def test_local_export_deleted_mid_render_leaves_no_video(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "out"
    runner = LocalExportRunner(tmp_path, tmp_path, out)
    monkeypatch.setattr(
        "copycut_api.export.subprocess.run",
        _fake_render(runner, during=lambda: runner.forget(["p1"])),
    )
    runner._states["p1"] = ExportState(1, "rendering")
    runner._render("p1", 1, {})
    assert runner.state("p1") is None
    assert list(out.iterdir()) == []


def test_local_export_skips_job_forgotten_while_queued(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Any] = []
    monkeypatch.setattr("copycut_api.export.subprocess.run", lambda *a, **k: calls.append(a))
    runner = LocalExportRunner(tmp_path, tmp_path, tmp_path / "out")
    runner._render("p1", 1, {})
    assert calls == []


def test_a_published_export_is_deleted_on_confirmation_or_after_an_hour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0005: the server keeps nothing."""
    now = [1000.0]
    runner = LocalExportRunner(tmp_path, tmp_path, tmp_path / "out", 3600, lambda: now[0])
    monkeypatch.setattr("copycut_api.export.subprocess.run", _fake_render(runner))
    for pid in ("p1", "p2"):
        runner._states[pid] = ExportState(1, "rendering")
        runner._render(pid, 1, {})
    assert runner.video("p1") is not None and runner.video("p2") is not None
    runner.forget(["p1"])  # the phone confirmed its download
    assert runner.video("p1") is None and not (tmp_path / "out" / "p1.mp4").exists()
    now[0] += 3601  # never confirmed: gone after an hour anyway
    assert runner.state("p2") is None and not (tmp_path / "out" / "p2.mp4").exists()


def test_confirming_an_export_is_owner_only(client: TestClient, export: FakeExport) -> None:
    pid = client.post("/v1/projects", json=TEMPLATE, headers=ALICE).json()["id"]
    assert client.delete(f"/v1/projects/{pid}/export", headers=BOB).status_code == 404
    assert client.delete(f"/v1/projects/{pid}/export", headers=ALICE).status_code == 204
