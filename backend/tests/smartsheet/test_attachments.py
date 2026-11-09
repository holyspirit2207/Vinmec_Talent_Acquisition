from .mock_api import FIXTURE, api, wire_attachment


def test_attachment_kinds_levels_and_version_change():
    special=[
      {"id":"a1","name":"same","type":"FILE","parent_type":"DISCUSSION","parent_id":"d1"},
      {"id":"a2","name":"same","type":"LINK","parent_type":"ROW","parent_id":FIXTURE["rows"][0]["row_id"]},]
    def mutate(path,page,body):
        if "/rows/" in path and FIXTURE["rows"][0]["row_id"] in path:
            body.update({"data":[wire_attachment(x) | ({"url":"https://external.invalid/x"} if x["type"]=="LINK" else {}) for x in special],"totalCount":2})
        if path.endswith("/attachments") and "/rows/" not in path:
            body.update({"data":[{"id":"s1","name":"sheet","attachmentType":"FILE","parentType":"SHEET","parentId":FIXTURE["sheet_id"]}],"totalCount":1})
        return body
    reader,_=api(versions=("v1","v1","v2"),mutate=mutate); snap=reader.fetch_snapshot(FIXTURE["sheet_id"])
    values=snap.rows[0].attachment_listing.attachments
    assert values[0].parent_type=="DISCUSSION"
    assert values[1].external_url=="https://external.invalid/x"
    assert [x.attachment_id for x in snap.sheet_attachments]==["s1"]
    assert all(x.attachment_id!="s1" for row in snap.rows for x in row.attachment_listing.attachments)
    assert snap.version_changed_during_import
