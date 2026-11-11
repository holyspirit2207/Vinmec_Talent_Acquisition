"""Synthetic-only coverage for AI-IN-05/06 and AI-LOG-01/07."""

import ast
from pathlib import Path

import pytest

from app.ai.normalize import NormalizedText, normalize_text


def test_nfkc_folds_full_width_lookalikes_with_content_free_audit() -> None:
    result = normalize_text("Ｓｙｎｔｈｅｔｉｃ １２３")
    assert result == NormalizedText(
        "Synthetic 123",
        ("nfkc_folded", "confusable_folded"),
        (("nfkc_folded", 12), ("confusable_folded", 12)),
    )


def test_zero_width_control_and_bidi_categories_have_separate_counts() -> None:
    result = normalize_text("A\u200b\u200dB\x00\x1fC\u202eD\u2066E")
    assert result.text == "ABCDE"
    assert result.flags == (
        "zero_width_removed",
        "control_removed",
        "bidi_override_removed",
    )
    assert result.counts == (
        ("zero_width_removed", 2),
        ("control_removed", 2),
        ("bidi_override_removed", 2),
    )


def test_cyrillic_lookalikes_fold_deterministically() -> None:
    result = normalize_text("\u0420\u0430\u0443 synthetic")
    assert result.text == "Pay synthetic"
    assert result.counts == (("confusable_folded", 3),)
    assert normalize_text("\u0420\u0430\u0443 synthetic") == result


def test_unmapped_cyrillic_is_preserved_as_an_adjacent_case() -> None:
    assert normalize_text("Ж synthetic") == NormalizedText("Ж synthetic", (), ())


def test_long_base64_is_flagged_without_decoding() -> None:
    blob = "U3ludGhldGljRGF0YU9ubHlOb1JlYWxQZXJzb25hbERhdGE="
    result = normalize_text(blob)
    assert result.text == blob
    assert result.counts == (("base64_blob_detected", 1),)


def test_percent_encoded_blob_is_flagged_without_decoding() -> None:
    blob = "%53%79%6e%74%68%65%74%69%63"
    result = normalize_text(blob)
    assert result.text == blob
    assert result.counts == (("percent_blob_detected", 1),)


def test_html_entity_blob_is_flagged_without_decoding() -> None:
    blob = "&#83;&#121;&#110;&#116;&#104;&#101;&#116;&#105;&#99;"
    result = normalize_text(blob)
    assert result.text == blob
    assert result.counts == (("html_entity_blob_detected", 1),)


def test_short_encoded_fragments_are_not_blob_flags() -> None:
    text = "U3ludA== %53%79 &amp;&amp;"
    assert normalize_text(text) == NormalizedText(text, (), ())


def test_text_idempotence_resets_modifications_but_retains_blob_detection() -> None:
    blob = "%53%79%6e%74%68%65%74%69%63"
    first = normalize_text("Ａ\u200b" + blob)
    second = normalize_text(first.text)
    assert second.text == first.text
    assert second.counts == (("percent_blob_detected", 1),)
    assert not {"nfkc_folded", "zero_width_removed"} & set(second.flags)


def test_vietnamese_precomposed_and_decomposed_diacritics_survive_nfkc() -> None:
    expected = "Ứng viên tiếng Việt"
    decomposed = "U\u031b\u0301ng vie\u0302n tie\u0302\u0301ng Vie\u0323\u0302t"
    assert normalize_text(expected).text == expected
    assert normalize_text(decomposed).text == expected


def test_plain_str_only_fails_closed_with_fixed_content_free_code() -> None:
    with pytest.raises(TypeError) as caught:
        normalize_text(b"synthetic")  # type: ignore[arg-type]
    assert str(caught.value) == "normalize_invalid_type"


def test_normalizer_has_no_io_network_or_logging_imports() -> None:
    path = Path(__file__).parents[1] / "app" / "ai" / "normalize.py"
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
    assert imports == {"__future__", "dataclasses", "re", "unicodedata"}
