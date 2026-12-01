"""Saved HR evaluations keep matching: identity equals what main (e78af95) computed.

main read real "Khối Chuyên môn (…)" rows with the support columns, so their stored position
was the "Cụ thể vị trí" answer. The comparison runs the frozen copy of main's mapping on the
same rows, for every block spelling, and checks the identity bytes are equal.
"""

from dataclasses import asdict

import pytest

from app.upload.evaluation_store import _identity
from app.upload.form_mapping import FORM_HEADERS, map_form_rows
from tests import legacy_form_mapping_e78af95 as legacy

BLOCKS = (
    "Khối Chuyên môn (Bác sỹ, Điều dưỡng, Dược, Chẩn đoán hình ảnh, Xét nghiệm)",
    "Khối Hỗ trợ (Các vị trí còn lại)",
    "Khối Y tế (Bác sĩ, Điều dưỡng)", "Khối Phi Y tế (Hành chính)",
    "Chuyên môn", "chuyên môn", "Hỗ trợ", "", "Khác (gộp)",
)


def _row(block, title="Điều dưỡng hồi sức (tự nhập)", department="Phòng ban khác"):
    values = {header: "" for header in FORM_HEADERS}
    values.update({"Họ tên Anh/Chị:": "Ứng viên Giả Mây", "Ngày nộp CV": "11/06/25 8:45 AM",
        "Bệnh viện mong muốn làm việc:": "Vinmec Cần Thơ", "Vị trí ứng tuyển thuộc Khối:": block,
        "(Khối Chuyên môn) Vị trí ứng tuyển:": "Điều dưỡng/KTV/Hộ sinh",
        "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển": "Khoa Nhi - Sơ sinh",
        "Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:": title,
        "(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:": department})
    return [values[header] for header in FORM_HEADERS]


@pytest.mark.parametrize("block", BLOCKS)
@pytest.mark.parametrize(("title", "department"), [
    ("Điều dưỡng hồi sức (tự nhập)", "Phòng ban khác"), ("", "Phòng CNTT"), ("Lễ tân", ""), ("", "")])
def test_identity_equals_main_for_every_block_spelling(block, title, department):
    row = _row(block, title, department)
    old = asdict(legacy.map_form_rows(list(FORM_HEADERS), [row])[0])
    new = asdict(map_form_rows(list(FORM_HEADERS), [row])[0])
    assert _identity(new) == _identity(old)


def test_real_clinical_identity_uses_the_specific_title_like_main():
    block = BLOCKS[0]
    new = asdict(map_form_rows(list(FORM_HEADERS), [_row(block)])[0])
    # Grouping uses the clinical position now; identity keeps main's value.
    assert new["position"] == "Điều dưỡng/KTV/Hộ sinh"
    assert new["identity_position"] == "Điều dưỡng hồi sức (tự nhập)"


def test_records_from_sessions_before_this_change_keep_their_position_identity():
    old_record = {"full_name": "A", "submitted_date": "2025-11-01", "position": "Lễ tân",
        "hospital": "H"}
    assert _identity(old_record) == _identity({**old_record, "identity_position": "Lễ tân",
        "position": "Phòng ban khác"})
