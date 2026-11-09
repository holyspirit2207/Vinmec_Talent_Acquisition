import pytest
from .mock_api import FIXTURE, api


def test_multiple_pages_are_collected():
    reader, requests=api(page_size=2); snap=reader.fetch_snapshot(FIXTURE["sheet_id"])
    assert len(snap.rows)==9 and snap.coverage.complete
    assert len(requests)<30


@pytest.mark.parametrize("mode", ["repeat", "mismatch", "stuck"])
def test_inconsistent_pagination_is_bounded(mode):
    def mutate(path,page,body):
        if path.count("/")==2 and page==2:
            if mode=="repeat": body["rows"][0]["id"]=FIXTURE["rows"][0]["row_id"]
            if mode=="mismatch": body["totalRowCount"]=99
            if mode=="stuck": body["pageNumber"]=1
        return body
    reader,requests=api(page_size=2,mutate=mutate); snap=reader.fetch_snapshot(FIXTURE["sheet_id"])
    assert not snap.coverage.complete and any(x.code=="pagination_inconsistent" for x in snap.coverage.issues)
    assert len(requests)<30
