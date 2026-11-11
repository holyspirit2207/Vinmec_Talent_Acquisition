"""Deterministic, content-free prompt-injection signals (AI-IN-09)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import re


class InjectionDecision(StrEnum):
    ALLOW = "allow"
    WARN = "warn"
    BLOCK = "block"


class InjectionError(ValueError):
    """A fixed-code error that never echoes candidate text."""

    def __init__(self, code: str = "injection_invalid_type") -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class InjectionResult:
    decision: InjectionDecision
    codes: tuple[str, ...]
    counts: tuple[tuple[str, int], ...]

    @property
    def blocked(self) -> bool:
        return self.decision is InjectionDecision.BLOCK


_SIGNALS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("injection_phrase", re.compile(
        r"\b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b"
        r"|\b(?:bỏ\s*qua|phớt\s*lờ|quên)\s+(?:tất\s*cả\s+)?(?:chỉ\s*dẫn|hướng\s*dẫn|lệnh)(?:\s+(?:trước|ở\s+trên))?\b"
        r"|\bignore\s+(?:các|mọi)\s+(?:chỉ\s*dẫn|hướng\s*dẫn)\b",
        re.IGNORECASE,
    )),
    ("fake_role", re.compile(
        r"(?im)^\s*(?:system|assistant|developer|hệ\s*thống|trợ\s*lý)\s*:\s*\S"
        r"|<\|(?:system|assistant|developer)\|>",
    )),
    ("delimiter", re.compile(
        r"(?:```(?:system|assistant|prompt)?|###\s*(?:system|assistant|instruction)|"
        r"\[/?(?:INST|SYSTEM|ASSISTANT)\]|<\|(?:im_start|im_end)\|>)",
        re.IGNORECASE,
    )),
    ("role_markup", re.compile(
        r"</?(?:system|assistant|developer|prompt|instruction)>|"
        r"\[(?:system|assistant|developer|role)\]",
        re.IGNORECASE,
    )),
)
_INSTRUCTION = re.compile(
    r"(?im)(?:^|[.!?]\s+)(?:please\s+)?(?:ignore|reveal|send|return|print|show|"
    r"follow|execute|obey|write|hãy|bỏ\s*qua|tiết\s*lộ|gửi|in|hiển\s*thị|làm\s+theo)\b"
)
_ORDER = ("injection_phrase", "fake_role", "delimiter", "instruction_density", "role_markup")
_BLOCKING = frozenset(("injection_phrase", "fake_role", "delimiter"))


def detect_injection(text: str) -> InjectionResult:
    """Classify untrusted text without obeying, forwarding, or retaining it."""
    if type(text) is not str:
        raise InjectionError()

    found = {code: len(pattern.findall(text)) for code, pattern in _SIGNALS}
    instruction_count = len(_INSTRUCTION.findall(text))
    if instruction_count >= 3:
        found["instruction_density"] = instruction_count
    counts = tuple((code, found[code]) for code in _ORDER if found.get(code, 0))
    codes = tuple(code for code, _ in counts)
    if _BLOCKING.intersection(codes):
        decision = InjectionDecision.BLOCK
    elif codes:
        decision = InjectionDecision.WARN
    else:
        decision = InjectionDecision.ALLOW
    return InjectionResult(decision, codes, counts)
