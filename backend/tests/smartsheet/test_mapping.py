from .mock_api import FIXTURE, api


def test_baseline_snapshot_contract():
    reader,_=api(); snap=reader.fetch_snapshot(FIXTURE["sheet_id"])
    assert len(snap.columns)==36 and len({x.column_id for x in snap.columns})==36
    assert (snap.counts.total_rows,snap.counts.candidates,snap.counts.placeholders,snap.counts.row_attachments)==(9,4,5,10)
    assert [len(x.attachment_listing.attachments) for x in snap.rows[:4]]==[2,1,1,6]
    assert all(isinstance(x.row_id,str) for x in snap.rows)
    phone=next(x for x in snap.rows[0].cells if x.raw_value=="0012345601")
    assert phone.raw_value.startswith("00")
