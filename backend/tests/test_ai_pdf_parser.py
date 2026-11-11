"""Synthetic-only checks for AI-IN-02, AI-EG-08, and AI-LOG-01/02/07."""

import ast
from io import BytesIO
from pathlib import Path
import time

import pytest

from app.ai import pdf_parser
from app.ai.pdf_parser import PdfParseCode, PdfParseError, PdfText, parse_pdf


def _pdf_with_text(*texts: str) -> bytes:
    """Build a small synthetic PDF without another PDF dependency import."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{4 + index * 2} 0 R" for index in range(len(texts)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(texts)} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for index, text in enumerate(texts):
        page_number = 4 + index * 2
        stream_number = page_number + 1
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode()
        objects.extend(
            (
                (
                    f"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 3 0 R >> >> "
                    f"/MediaBox [0 0 612 792] /Contents {stream_number} 0 R >>"
                ).encode(),
                b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
            )
        )

    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, body in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    output.extend(b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets[1:]))
    output.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(output)


def _assert_code(document: bytes, code: PdfParseCode, **limits: object) -> None:
    with pytest.raises(PdfParseError) as caught:
        parse_pdf(document, **limits)
    assert caught.value.code is code
    assert str(caught.value) == code.value


def test_valid_synthetic_pdf_returns_only_text_and_page_count() -> None:
    result = parse_pdf(_pdf_with_text("Synthetic alpha", "Synthetic beta"))
    assert result == PdfText("Synthetic alphaSynthetic beta", 2)
    assert result.__slots__ == ("text", "page_count")


def test_encrypted_and_truncated_pdfs_fail_closed() -> None:
    writer = pdf_parser.pypdf.PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.encrypt("synthetic-password")
    encrypted = BytesIO()
    writer.write(encrypted)

    _assert_code(encrypted.getvalue(), PdfParseCode.ENCRYPTED)
    _assert_code(_pdf_with_text("synthetic")[:-24], PdfParseCode.MALFORMED)


def test_all_named_active_content_markers_are_rejected() -> None:
    clean = _pdf_with_text("synthetic")
    for marker in (b"/JavaScript", b"/OpenAction", b"/Launch", b"/EmbeddedFile"):
        _assert_code(clean + marker, PdfParseCode.ACTIVE_CONTENT)


def test_page_limit_rejects_overflow_and_accepts_boundary() -> None:
    assert parse_pdf(_pdf_with_text("one", "two"), page_limit=2).page_count == 2
    _assert_code(_pdf_with_text("one", "two"), PdfParseCode.PAGE_LIMIT, page_limit=1)


def test_character_limit_rejects_overflow_without_partial_text() -> None:
    assert parse_pdf(_pdf_with_text("12345"), character_limit=5).text == "12345"
    _assert_code(_pdf_with_text("12345", "6"), PdfParseCode.CHARACTER_LIMIT, character_limit=5)


def test_input_limit_rejects_before_parser_process() -> None:
    document = _pdf_with_text("synthetic")
    _assert_code(document, PdfParseCode.INPUT_TOO_LARGE, input_limit=len(document) - 1)


def test_timeout_terminates_hung_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    def hang(*_args: object) -> None:
        time.sleep(10)

    monkeypatch.setattr(pdf_parser, "_parse_in_child", hang)
    started = time.monotonic()
    _assert_code(_pdf_with_text("synthetic"), PdfParseCode.TIMEOUT, timeout_seconds=0.05)
    assert time.monotonic() - started < 2


def test_timeout_terminates_child_that_sends_then_hangs(monkeypatch: pytest.MonkeyPatch) -> None:
    def send_then_hang(*args: object) -> None:
        args[-1].send((True, "synthetic", 1))
        time.sleep(10)

    monkeypatch.setattr(pdf_parser, "_parse_in_child", send_then_hang)
    started = time.monotonic()
    _assert_code(_pdf_with_text("synthetic"), PdfParseCode.TIMEOUT, timeout_seconds=0.05)
    assert time.monotonic() - started < 2


def test_malformed_ipc_message_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def send_empty_tuple(*args: object) -> None:
        args[-1].send(())

    monkeypatch.setattr(pdf_parser, "_parse_in_child", send_empty_tuple)
    _assert_code(_pdf_with_text("synthetic"), PdfParseCode.INTERNAL)


def test_pypdf_import_is_isolated_and_no_network_or_logging_exists() -> None:
    backend = Path(__file__).parents[1]
    imports: list[Path] = []
    for path in backend.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(alias.name == "pypdf" for alias in node.names):
                imports.append(path.relative_to(backend))
            if isinstance(node, ast.ImportFrom) and node.module == "pypdf":
                imports.append(path.relative_to(backend))
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "import_module"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value == "pypdf"
            ):
                imports.append(path.relative_to(backend))
    assert imports == [Path("app/ai/pdf_parser.py")]

    parser_tree = ast.parse((backend / "app/ai/pdf_parser.py").read_text(encoding="utf-8"))
    imported_modules = {
        alias.name
        for node in ast.walk(parser_tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert imported_modules.isdisjoint({"socket", "logging"})
