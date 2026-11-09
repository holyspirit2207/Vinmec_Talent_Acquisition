from pathlib import Path
import unicodedata
import pytest

from app.export.sanitize import attachment_name, candidate_folder, contained, sanitize_name


@pytest.mark.parametrize("name", ["../x.pdf", "..\\x.pdf", "/tmp/x", "CON.zip", "a<b>:c?.pdf", "trail. "])
def test_names_are_safe(name):
    result = sanitize_name(name)
    assert not any(x in result for x in '/\\<>:"|?*')
    assert not result.endswith((".", " "))
    assert result.upper() != "CON.ZIP"


def test_nfc_extension_length_identity_and_containment(tmp_path):
    result = attachment_name("123", "Nguye\u0302n" + "x" * 300 + ".pdf")
    assert result.startswith("123__") and result.endswith(".pdf") and len(result) <= 180
    assert unicodedata.is_normalized("NFC", result)
    assert candidate_folder(None, "r1") == "NO-CODE__r1"
    assert contained(tmp_path, result).is_relative_to(tmp_path.resolve())
    with pytest.raises(ValueError): contained(tmp_path, "..", "escape")
