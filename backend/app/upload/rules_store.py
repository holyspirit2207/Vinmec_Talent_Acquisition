"""Validated, atomic storage for completeness rules."""
from __future__ import annotations
import json
import logging
import os
from pathlib import Path
import stat
from uuid import uuid4
from .completeness import CompletenessConfigError, serializable_rules, validate_rules

MAX_RULES_BYTES = 256 * 1024
log = logging.getLogger(__name__)

class RulesStoreError(Exception):
    def __init__(self, code: str): self.code = code; super().__init__(code)

class RulesStore:
    def __init__(self, data_dir: Path | str): self.data_dir = Path(data_dir)
    def load(self) -> dict:
        from .completeness import load_rules
        return load_rules(self.data_dir)
    def validate_bytes(self, content: bytes) -> tuple[dict, bytes]:
        if len(content) > MAX_RULES_BYTES: raise RulesStoreError("rules_too_large")
        try:
            rules = validate_rules(json.loads(content.decode("utf-8")))
            normalized = serializable_rules(rules)
            return normalized, json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        except CompletenessConfigError as exc:
            raise RulesStoreError(exc.code if exc.code.startswith("fit_") else "rules_invalid")
        except (UnicodeError, json.JSONDecodeError, TypeError): raise RulesStoreError("rules_invalid")
    def replace(self, content: bytes) -> dict:
        normalized, encoded = self.validate_bytes(content)
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        dflags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        temporary, directory_fd = f".completeness-rules-{uuid4().hex}.tmp", None
        try:
            directory_fd = os.open(self.data_dir, dflags)
            try:
                info = os.stat("completeness_rules.json", dir_fd=directory_fd, follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode): raise RulesStoreError("rules_target_unsafe")
            except FileNotFoundError: pass
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600, dir_fd=directory_fd)
            with os.fdopen(fd, "wb") as handle:
                handle.write(encoded); handle.flush()
                os.fchmod(handle.fileno(), 0o600)
                if stat.S_IMODE(os.fstat(handle.fileno()).st_mode) != 0o600:
                    raise RulesStoreError("rules_write_failed")
                os.fsync(handle.fileno())
            # Atomic commit point: preparation failures above preserve the prior target.
            os.replace(temporary, "completeness_rules.json", src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
            # The new entry is committed once replace succeeds. Directory sync is
            # best-effort durability and must not be reported as an unchanged refusal.
            try: os.fsync(directory_fd)
            except OSError: log.warning("Rules committed error_code=rules_directory_sync_failed")
            return normalized
        except RulesStoreError: raise
        except OSError: raise RulesStoreError("rules_write_failed")
        finally:
            if directory_fd is not None:
                try: os.unlink(temporary, dir_fd=directory_fd)
                except OSError: pass
                try: os.close(directory_fd)
                except OSError: pass
