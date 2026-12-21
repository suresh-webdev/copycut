"""Project storage. In-memory for now; Firestore later behind the same interface (ADR 0008)."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol


@dataclass(slots=True)
class StoredProject:
    id: str
    owner_id: str
    doc: dict[str, Any]
    version: int = 1
    history: list[dict[str, Any]] = field(default_factory=list)  # for undo
    soundtrack: Path | None = None  # server-side match metadata, never serialized to clients


class ProjectStore(Protocol):
    def create(
        self, owner_id: str, doc: dict[str, Any], *, soundtrack: Path | None = None
    ) -> StoredProject: ...
    def get(self, project_id: str) -> StoredProject | None: ...
    def list_for(self, owner_id: str) -> list[StoredProject]: ...
    def update(self, project_id: str, doc: dict[str, Any], keep: int) -> StoredProject: ...
    def undo(self, project_id: str) -> StoredProject | None: ...
    def delete_all_for(self, owner_id: str) -> int: ...


class InMemoryProjectStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[str, StoredProject] = {}

    def create(
        self, owner_id: str, doc: dict[str, Any], *, soundtrack: Path | None = None
    ) -> StoredProject:
        pid = f"proj_{uuid.uuid4().hex[:20]}"
        doc = {**doc, "id": pid}
        sp = StoredProject(id=pid, owner_id=owner_id, doc=doc, soundtrack=soundtrack)
        with self._lock:
            self._items[pid] = sp
        return sp

    def get(self, project_id: str) -> StoredProject | None:
        with self._lock:
            sp = self._items.get(project_id)
            # Versions and documents are replaced together under the lock. Hold a snapshot
            # so a queued preview cannot label a newer document as an older version.
            return None if sp is None else replace(sp, history=list(sp.history))

    def list_for(self, owner_id: str) -> list[StoredProject]:
        with self._lock:
            return [p for p in self._items.values() if p.owner_id == owner_id]

    def update(self, project_id: str, doc: dict[str, Any], keep: int) -> StoredProject:
        """Replace the document; the previous one goes onto the undo history (last `keep`)."""
        with self._lock:
            sp = self._items[project_id]
            sp.history.append(sp.doc)
            del sp.history[:-keep]
            sp.doc = {**doc, "id": sp.id}
            sp.version += 1
            return sp

    def undo(self, project_id: str) -> StoredProject | None:
        """Restore the previous document. None when there is nothing to undo."""
        with self._lock:
            sp = self._items[project_id]
            if not sp.history:
                return None
            sp.doc = sp.history.pop()
            sp.version += 1
            return sp

    def delete_all_for(self, owner_id: str) -> int:
        with self._lock:
            ids = [k for k, v in self._items.items() if v.owner_id == owner_id]
            for k in ids:
                del self._items[k]
        return len(ids)
