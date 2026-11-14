"""Synthetic-only coverage for AI-IN-07/08 and AI-LOG-01/07."""

import ast
from dataclasses import FrozenInstanceError
import logging
from pathlib import Path

import pytest

from app.ai.redact import RedactionError, RedactionMap, redact_text


def test_all_contracted_pii_types_are_replaced_and_round_trip_exactly() -> None:
    originals = (
        "lan.synthetic@example.test",
        "+84 912 345 678",
        "079203004567",
        "14/02/1993",
        "42 Đường Mô Phỏng, Phường Thử Nghiệm",
    )
    source = (
        f"Email: {originals[0]}\nPhone: {originals[1]}\nCCCD: {originals[2]}\n"
        f"DOB: {originals[3]}\nĐịa chỉ: {originals[4]}"
    )

    result = redact_text(source)

    assert result.restore() == source
    assert [token for token in result.text.split() if token.startswith("[[")]
    assert all(original not in result.text for original in originals)
    assert all(original not in repr(result.preview) for original in originals)
    assert {kind for kind, count in result.preview.counts if count} == {
        "email", "phone", "national_id", "dob", "address"
    }


def test_phone_formats_and_adjacent_plain_numbers_are_distinguished() -> None:
    source = "Phones: 0912.345.678, 84 (987) 654 321; employee code 12345678."
    result = redact_text(source)
    assert "[[PHONE_0001]]" in result.text
    assert "[[PHONE_0002]]" in result.text
    assert "12345678" in result.text
    assert result.restore() == source


def test_nine_and_twelve_digit_national_ids_are_typed_and_unique() -> None:
    source = "Old ID 123 456 789; new ID 001-204-006-789."
    result = redact_text(source)
    assert result.text == "Old ID [[NATIONAL_ID_0001]]; new ID [[NATIONAL_ID_0002]]."
    assert result.restore() == source


def test_supported_dob_orders_and_separators_round_trip() -> None:
    source = "DOB 9-8-1988; ISO DOB 2001.12.31; invalid 42/19/2020 remains."
    result = redact_text(source)
    assert result.preview.counts == (("dob", 2),)
    assert "42/19/2020" in result.text
    assert result.restore() == source


def test_address_labels_are_case_insensitive_and_line_bounded() -> None:
    source = "ADDRESS: 7 Synthetic Avenue, Test Ward\nRole: Engineer\nResidence: 8 Mock Lane"
    result = redact_text(source)
    assert result.preview.counts == (("address", 2),)
    assert "Role: Engineer" in result.text
    assert result.restore() == source


def test_redacted_text_preview_and_object_forms_disclose_no_originals() -> None:
    originals = ("safe.synthetic@example.test", "0987 111 222")
    result = redact_text(f"Contact {originals[0]} or {originals[1]}")
    exposed = (result.text, repr(result.preview), str(result.preview), repr(result.mapping), str(result.mapping))
    assert all(original not in value for original in originals for value in exposed)
    assert repr(result.mapping) == "RedactionMap(entries=2)"


def test_mapping_logging_is_content_free_and_mapping_is_frozen(caplog: pytest.LogCaptureFixture) -> None:
    original = "audit.synthetic@example.test"
    result = redact_text(original)
    with caplog.at_level(logging.INFO):
        logging.getLogger("synthetic.redaction").info("mapping=%s", result.mapping)
    assert original not in caplog.text
    assert "mapping=RedactionMap(entries=1)" in caplog.text
    with pytest.raises(FrozenInstanceError):
        result.mapping._entries = ()  # type: ignore[misc]


def test_preexisting_placeholder_like_text_is_neutralized_and_restored() -> None:
    source = "Literal [[EMAIL_0001]] and [[PHONE_9999]], actual: x.synthetic@example.test"
    result = redact_text(source)
    placeholders = [value for value in result.text.split() if value.startswith("[[")]
    assert "[[EMAIL_0001]]" not in result.text
    assert "[[PHONE_9999]]" not in result.text
    assert len(placeholders) == len(set(placeholders)) == 3
    assert result.preview.counts == (("literal", 2), ("email", 1))
    assert result.restore() == source


def test_duplicate_pii_occurrences_get_distinct_placeholders() -> None:
    email = "repeat.synthetic@example.test"
    result = redact_text(f"{email} then {email}")
    assert result.text == "[[EMAIL_0001]] then [[EMAIL_0002]]"
    assert result.restore() == f"{email} then {email}"


def test_invalid_input_mapping_and_restore_state_fail_with_fixed_codes() -> None:
    with pytest.raises(RedactionError, match="^redaction_invalid_type$"):
        redact_text(b"synthetic")  # type: ignore[arg-type]
    with pytest.raises(RedactionError, match="^redaction_invalid_mapping$"):
        RedactionMap((("bad", "synthetic"),))
    result = redact_text("state.synthetic@example.test")
    with pytest.raises(RedactionError, match="^redaction_invalid_state$"):
        result.mapping.restore("placeholder removed")
    with pytest.raises(RedactionError, match="^redaction_invalid_state$"):
        result.mapping.restore(result.text + result.text)


def test_module_has_no_io_network_logging_or_serializing_imports() -> None:
    path = Path(__file__).parents[1] / "app" / "ai" / "redact.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imports = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imports.update(
        node.module.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
    )
    assert imports == {"__future__", "dataclasses", "re", "typing", "unicodedata"}
