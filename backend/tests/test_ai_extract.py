"""Synthetic-only tests for AI-IN-01/03/04 and AI-LOG-01/02/07."""

import ast
from io import BytesIO
from pathlib import Path
import zipfile

import pytest

from app.ai.docx_parser import DocxParseCode, DocxParseError, parse_docx
from app.ai.extract import ExtractedText, extract_text
from app.ai.sniff import DocumentType, SniffCode, SniffError, sniff_document


WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _docx(document_xml: str, **members: bytes) -> bytes:
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", b"<Types/>")
        archive.writestr("word/document.xml", document_xml.encode())
        for name, value in members.items():
            member_name = name.replace("__", "/").replace("_xml_rels", ".xml.rels").replace("_bin", ".bin")
            archive.writestr(member_name, value)
    return output.getvalue()


def _document(*runs: str) -> str:
    return f'<w:document xmlns:w="{WORD_NS}"><w:body>{"".join(runs)}</w:body></w:document>'


def _run(text: str, properties: str = "") -> str:
    return f"<w:r>{properties}<w:t>{text}</w:t></w:r>"


def _assert_docx_code(document: bytes, code: DocxParseCode, **limits: int) -> None:
    with pytest.raises(DocxParseError) as caught:
        parse_docx(document, **limits)
    assert caught.value.code is code
    assert str(caught.value) == code.value


def _pdf_with_text(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 3 0 R >> >> /MediaBox [0 0 612 792] /Contents 5 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    )
    output = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(output)
    output.extend(b"xref\n0 6\n0000000000 65535 f \n")
    output.extend(b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets))
    output.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(output)


def test_sniff_ignores_mismatched_metadata_by_accepting_only_bytes() -> None:
    docx = _docx(_document(_run("Synthetic DOCX")))
    assert sniff_document(docx) is DocumentType.DOCX
    assert sniff_document(_pdf_with_text("Synthetic PDF")) is DocumentType.PDF
    assert tuple(extract_text.__annotations__) == ("document", "return")


def test_unknown_and_fake_zip_types_use_fixed_code() -> None:
    for document in (b"synthetic unknown", b"PK\x03\x04not-a-zip"):
        with pytest.raises(SniffError) as caught:
            sniff_document(document)
        assert caught.value.code is SniffCode.UNKNOWN_TYPE
        assert str(caught.value) == SniffCode.UNKNOWN_TYPE.value


def test_input_and_entry_caps_precede_archive_expansion_and_xml_parse() -> None:
    malformed_xml = _docx("<not-closed", extra=b"synthetic")
    _assert_docx_code(malformed_xml, DocxParseCode.INPUT_TOO_LARGE, input_limit=len(malformed_xml) - 1)
    _assert_docx_code(malformed_xml, DocxParseCode.ARCHIVE_LIMIT, entry_limit=2)


def test_expanded_size_and_ratio_caps_reject_synthetic_zip_bombs() -> None:
    document = _docx(_document(_run("Synthetic")), payload=b"A" * 20_000)
    _assert_docx_code(document, DocxParseCode.ARCHIVE_LIMIT, expanded_limit=1_000)
    _assert_docx_code(document, DocxParseCode.COMPRESSION_RATIO, ratio_limit=2)


def test_macro_and_embedded_object_members_are_rejected() -> None:
    clean_xml = _document(_run("Synthetic"))
    _assert_docx_code(
        _docx(clean_xml, word__vbaProject_bin=b"synthetic macro"),
        DocxParseCode.ACTIVE_CONTENT,
    )
    _assert_docx_code(
        _docx(clean_xml, word__embeddings__object1_bin=b"synthetic object"),
        DocxParseCode.ACTIVE_CONTENT,
    )


def test_xml_embedded_object_and_external_relationship_are_rejected() -> None:
    object_xml = _document(f"<w:r><w:object/></w:r>")
    _assert_docx_code(_docx(object_xml), DocxParseCode.ACTIVE_CONTENT)
    relationships = (
        f'<Relationships xmlns="{REL_NS}">'
        '<Relationship Id="rId1" Target="https://synthetic.invalid" TargetMode="External"/>'
        "</Relationships>"
    ).encode()
    _assert_docx_code(
        _docx(_document(_run("Synthetic")), word___rels__document_xml_rels=relationships),
        DocxParseCode.EXTERNAL_RELATIONSHIP,
    )


def test_dtd_and_entity_declarations_are_rejected_before_xml_parser() -> None:
    for declaration in ("<!DOCTYPE w:document []>", '<!ENTITY x "synthetic">'):
        xml = declaration + _document(_run("Synthetic"))
        _assert_docx_code(_docx(xml), DocxParseCode.UNSAFE_XML)


def test_hidden_vanish_white_and_tiny_text_is_removed_and_flagged() -> None:
    xml = _document(
        _run("Visible"),
        _run("Vanish", "<w:rPr><w:vanish/></w:rPr>"),
        _run("White", '<w:rPr><w:color w:val="ffffff"/></w:rPr>'),
        _run("Tiny", '<w:rPr><w:sz w:val="2"/></w:rPr>'),
    )
    result = parse_docx(_docx(xml))
    assert result.text == "Visible"
    assert result.hidden_text_removed is True


def test_visible_style_boundary_is_retained_without_audit_flag() -> None:
    xml = _document(_run("Visible", '<w:rPr><w:sz w:val="4"/><w:color w:val="000000"/></w:rPr>'))
    result = parse_docx(_docx(xml))
    assert result.text == "Visible"
    assert result.hidden_text_removed is False


def test_character_cap_accepts_boundary_and_rejects_overflow() -> None:
    document = _docx(_document(_run("12345")))
    assert parse_docx(document, character_limit=5).text == "12345"
    _assert_docx_code(document, DocxParseCode.CHARACTER_LIMIT, character_limit=4)


def test_facade_returns_docx_audit_and_delegates_pdf_to_isolated_wrapper() -> None:
    docx = extract_text(_docx(_document(_run("Public"), _run("Hidden", "<w:rPr><w:vanish/></w:rPr>"))))
    assert docx == ExtractedText("Public", DocumentType.DOCX, None, True)
    pdf = extract_text(_pdf_with_text("Synthetic PDF"))
    assert pdf == ExtractedText("Synthetic PDF", DocumentType.PDF, 1, False)


def test_only_pdf_wrapper_imports_pypdf() -> None:
    backend = Path(__file__).parents[1]
    importing = []
    for path in backend.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(alias.name == "pypdf" for alias in node.names):
                importing.append(path.relative_to(backend))
            if isinstance(node, ast.ImportFrom) and node.module == "pypdf":
                importing.append(path.relative_to(backend))
    assert importing == [Path("app/ai/pdf_parser.py")]
