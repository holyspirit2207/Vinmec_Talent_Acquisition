"""Bounded, isolated PDF text extraction (AI-IN-02 and AI-LOG-01/02)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from io import BytesIO
import multiprocessing
from multiprocessing.connection import Connection
from time import monotonic

import pypdf


MAX_INPUT_BYTES = 10 * 1024 * 1024
MAX_PAGES = 25
MAX_CHARACTERS = 100_000
PARSE_TIMEOUT_SECONDS = 5.0

_ACTIVE_MARKERS = (b"/JavaScript", b"/OpenAction", b"/Launch", b"/EmbeddedFile")


class PdfParseCode(str, Enum):
    """Fixed, content-free failure categories crossing the parser boundary."""

    INPUT_TOO_LARGE = "pdf_input_too_large"
    ACTIVE_CONTENT = "pdf_active_content"
    ENCRYPTED = "pdf_encrypted"
    MALFORMED = "pdf_malformed"
    PAGE_LIMIT = "pdf_page_limit"
    CHARACTER_LIMIT = "pdf_character_limit"
    TIMEOUT = "pdf_timeout"
    INTERNAL = "pdf_internal"


class PdfParseError(Exception):
    """A fail-closed error whose public representation contains only its code."""

    def __init__(self, code: PdfParseCode) -> None:
        self.code = code
        super().__init__(code.value)


@dataclass(frozen=True, slots=True)
class PdfText:
    """The complete allow-listed parser result."""

    text: str
    page_count: int


def _stop_process(process: multiprocessing.Process, timeout_seconds: float) -> None:
    """Stop a child without introducing an unbounded cleanup wait."""
    if process.is_alive():
        process.terminate()
        process.join(timeout_seconds)
    if process.is_alive():
        process.kill()
        process.join(timeout_seconds)


def _parse_in_child(
    document: bytes,
    page_limit: int,
    character_limit: int,
    sender: Connection,
) -> None:
    """Parse untrusted bytes and send only allow-listed primitives."""
    try:
        reader = pypdf.PdfReader(BytesIO(document), strict=True)
        if reader.is_encrypted:
            sender.send((False, PdfParseCode.ENCRYPTED.value))
            return

        page_count = len(reader.pages)
        if page_count > page_limit:
            sender.send((False, PdfParseCode.PAGE_LIMIT.value))
            return

        parts: list[str] = []
        character_count = 0
        for page in reader.pages:
            text = page.extract_text() or ""
            character_count += len(text)
            if character_count > character_limit:
                sender.send((False, PdfParseCode.CHARACTER_LIMIT.value))
                return
            parts.append(text)
        sender.send((True, "".join(parts), page_count))
    except Exception:
        # Library objects and input-bearing exception text never cross the boundary.
        sender.send((False, PdfParseCode.MALFORMED.value))
    finally:
        sender.close()


def parse_pdf(
    document: bytes,
    *,
    input_limit: int = MAX_INPUT_BYTES,
    page_limit: int = MAX_PAGES,
    character_limit: int = MAX_CHARACTERS,
    timeout_seconds: float = PARSE_TIMEOUT_SECONDS,
) -> PdfText:
    """Extract all text in a bounded subprocess or raise a fixed coded error.

    This boundary performs no network or logging (AI-EG-08, AI-LOG-01, AI-LOG-07).
    """
    if not isinstance(document, bytes):
        raise PdfParseError(PdfParseCode.MALFORMED)
    if len(document) > input_limit:
        raise PdfParseError(PdfParseCode.INPUT_TOO_LARGE)
    if any(marker in document for marker in _ACTIVE_MARKERS):
        raise PdfParseError(PdfParseCode.ACTIVE_CONTENT)

    context = multiprocessing.get_context("fork")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(
        target=_parse_in_child,
        args=(document, page_limit, character_limit, sender),
        daemon=True,
    )
    try:
        deadline = monotonic() + timeout_seconds
        process.start()
        sender.close()
        if not receiver.poll(timeout_seconds):
            _stop_process(process, timeout_seconds)
            raise PdfParseError(PdfParseCode.TIMEOUT)
        message = receiver.recv()
        process.join(max(0.0, deadline - monotonic()))
        if process.is_alive():
            _stop_process(process, timeout_seconds)
            raise PdfParseError(PdfParseCode.TIMEOUT)
    except PdfParseError:
        raise
    except Exception:
        _stop_process(process, timeout_seconds)
        raise PdfParseError(PdfParseCode.INTERNAL) from None
    finally:
        receiver.close()

    if process.exitcode != 0 or not isinstance(message, tuple) or len(message) < 2:
        raise PdfParseError(PdfParseCode.INTERNAL)
    if message[0] is not True:
        try:
            code = PdfParseCode(message[1])
        except (ValueError, IndexError):
            code = PdfParseCode.INTERNAL
        raise PdfParseError(code)
    if len(message) != 3 or not isinstance(message[1], str) or not isinstance(message[2], int):
        raise PdfParseError(PdfParseCode.INTERNAL)
    return PdfText(text=message[1], page_count=message[2])
