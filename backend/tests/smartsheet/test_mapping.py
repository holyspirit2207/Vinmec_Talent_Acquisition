from .mock_api import FIXTURE, api


def test_baseline_snapshot_contract():
    reader,_=api(); snap=reader.fetch_snapshot(FIXTURE["sheet_id"])
    assert len(snap.columns)==36 and len({x.column_id for x in snap.columns})==36
    assert (snap.counts.total_rows,snap.counts.candidates,snap.counts.placeholders,snap.counts.row_attachments)==(9,4,5,10)
    assert [len(x.attachment_listing.attachments) for x in snap.rows[:4]]==[2,1,1,6]
    assert all(isinstance(x.row_id,str) for x in snap.rows)
    phone=next(x for x in snap.rows[0].cells if x.raw_value=="0012345601")
    assert phone.raw_value.startswith("00")


def test_populated_row_without_candidate_code_is_not_placeholder():
    def mutate(path, page, body):
        if path.count("/") == 2:
            row = body["rows"][0]
            row["cells"][0]["value"] = None
            row["cells"][1]["value"] = "populated"
        return body
    reader, requests = api(mutate=mutate)
    snapshot = reader.fetch_snapshot(FIXTURE["sheet_id"])
    row = snapshot.rows[0]
    assert row.candidate_code is None and not row.is_placeholder
    assert row.attachment_listing.status.value == "complete"
    assert any(f"/rows/{row.row_id}/attachments" in request.url.path for request in requests)
