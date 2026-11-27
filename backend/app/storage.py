"""Typed application storage entry point backed by the existing local stores."""

from __future__ import annotations

import time
from pathlib import Path
import stat
from typing import Any, AsyncIterable, Protocol

from starlette.datastructures import State

from .ai.budget import BudgetResult, BudgetStore
from .ai.synthetic_gate import KEY_FILENAME
from .config import Settings
from .upload.evaluation_store import EvaluationStore
from .upload.rules_store import RulesStore
from .upload.store import UploadStore


class UploadStorage(Protocol):
    def ensure_available(self) -> None: ...
    def create_session(self, *, session_id: str | None = None,
            persistent: bool = False) -> dict: ...
    def get_session(self, session_id: str, *, touch: bool = True) -> tuple[Path, dict]: ...
    async def store_stream(self, session_id: str, kind: str, name: str,
            stream: AsyncIterable[bytes], content_length: str | None) -> dict: ...
    def find_file(self, session_id: str, file_id: str) -> tuple[Any, dict]: ...
    def assign_attachment(self, session_id: str, file_id: str,
            candidate_code: str | None) -> dict: ...
    def open_sheet(self, session_id: str) -> tuple[Any | None, dict]: ...
    def ai_sources(self, session_id: str,
            candidate_id: str) -> tuple[Path | None, Path | None, dict]: ...
    def ai_candidate_codes(self, session_id: str) -> tuple[str, ...]: ...
    def ai_pending_codes(self, session_id: str) -> tuple[str, ...]: ...
    def ai_batch_sources(self, session_id: str) -> tuple[Path | None,
            dict[str, tuple[Path | None, dict]], tuple[str, ...]]: ...
    def validate_ai_source(self, path: Path) -> None: ...
    def save_ai_fit(self, session_id: str, candidate_id: str, fit: dict) -> None: ...
    def save_ai_result(self, session_id: str, candidate_id: str, result: dict) -> dict: ...
    def save_ai_notes(self, session_id: str, candidate_id: str, notes: list[dict]) -> None: ...
    def ai_notes(self, session_id: str) -> dict[str, list[dict]]: ...
    def claim_ai_question(self, session_id: str, limit: int) -> bool: ...
    def list_positions(self) -> list[str]: ...
    def list_saved(self) -> list[dict]: ...
    def delete_session(self, session_id: str) -> None: ...
    def sweep_expired(self, *, now: float | None = None) -> None: ...
    def purge_all(self) -> None: ...
    def synthetic_sheet(self, session_id: str) -> bool: ...


class EvaluationStorage(Protocol):
    def snapshot(self) -> tuple[bytes | None, dict]: ...
    def effective(self, record: dict,
            snapshot: tuple[bytes | None, dict]) -> tuple[str | None, str]: ...
    def update(self, record: dict, evaluation: str | None) -> tuple[str | None, str]: ...


class RulesStorage(Protocol):
    def load(self) -> dict: ...
    def replace(self, content: bytes) -> dict: ...


class AIBudgetStorage(Protocol):
    ready: bool
    def reserve(self, candidate_id: str, upload_id: str,
            token_count: int) -> BudgetResult: ...
    def finish(self, reservation: str, upload_id: str, success: bool,
            latency_bucket: str = "none") -> BudgetResult: ...


class Storage(Protocol):
    uploads: UploadStorage
    evaluations: EvaluationStorage
    rules: RulesStorage
    ai_budget: AIBudgetStorage | None
    def prepare_demo(self, key: bytes, rules_source: Path) -> None: ...


class StorageState(State):
    """Application state with a live compatibility alias for the AI budget."""

    def __setattr__(self, key, value):
        if key == "ai_budget":
            self.storage.ai_budget = value
            return
        super().__setattr__(key, value)

    def __getattr__(self, key):
        if key == "ai_budget":
            return self.storage.ai_budget
        return super().__getattr__(key)


class LocalStorage:
    """The current local-file stores, grouped behind one replaceable object."""

    def __init__(self, settings: Settings, *, ai_budget=None):
        self.data_dir = Path(settings.data_dir)
        self.uploads = UploadStore(settings.data_dir)
        self.evaluations = EvaluationStore(settings.data_dir)
        self.rules = RulesStore(settings.data_dir)
        self.ai_budget = ai_budget
        if (settings.ai_enabled and self.ai_budget is None
                and settings.ai_monthly_token_cap is not None):
            self.ai_budget = BudgetStore(
                settings.data_dir, settings.ai_monthly_token_cap, time.time)

    def prepare_demo(self, key: bytes, rules_source: Path) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        if hasattr(self.data_dir, "chmod"):
            self.data_dir.chmod(stat.S_IRWXU)
        key_path = self.data_dir / KEY_FILENAME
        key_path.write_bytes(key)
        key_path.chmod(0o600)
        if rules_source.is_file():
            (self.data_dir / rules_source.name).write_bytes(rules_source.read_bytes())


def build_storage(settings: Settings, *, ai_budget=None) -> Storage:
    if settings.database_url is not None and not settings.demo_mode:
        from .db import DatabaseStorage
        return DatabaseStorage(settings, ai_budget=ai_budget)
    return LocalStorage(settings, ai_budget=ai_budget)
