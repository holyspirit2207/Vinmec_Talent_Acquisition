"""Deterministic, content-free prompt-injection signals (AI-IN-09)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import re


class InjectionDecision(StrEnum):
    ALLOW = "allow"
    BLOCK = "block"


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
_MAX_INPUT_LENGTH = 1_000_000
_ERROR_RESULT = InjectionResult(
    InjectionDecision.BLOCK,
    ("injection_input_error",),
    (("injection_input_error", 1),),
)


def detect_injection(text: str) -> InjectionResult:
    """Classify untrusted text without obeying, forwarding, or retaining it."""
    if type(text) is not str or len(text) > _MAX_INPUT_LENGTH:
        return _ERROR_RESULT
    try:
        found = {code: len(pattern.findall(text)) for code, pattern in _SIGNALS}
        instruction_count = len(_INSTRUCTION.findall(text))
        if instruction_count >= 3:
            found["instruction_density"] = instruction_count
        counts = tuple((code, found[code]) for code in _ORDER if found.get(code, 0))
        codes = tuple(code for code, _ in counts)
        decision = InjectionDecision.BLOCK if codes else InjectionDecision.ALLOW
        return InjectionResult(decision, codes, counts)
    except Exception:
        return _ERROR_RESULT
