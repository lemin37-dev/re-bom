import pytest

from rebom.ingestion.rescue_api import ApiResult
from rebom.ingestion.shelter_api import collect_shelters


def make_fetch(pages, total, code="00"):
    def fetch(params, url):
        return ApiResult(
            status_code=200,
            result_code=code,
            total_count=total,
            items=pages.get(params["pageNo"], []),
        )

    return fetch


def test_complete_collection():
    fetch = make_fetch(
        {1: [{"careRegNo": "001"}, {"careRegNo": "002"}]},
        total=2,
    )

    rows, manifest = collect_shelters(fetch=fetch)

    assert len(rows) == 2
    assert manifest["collection_status"] == "COMPLETE"
    assert manifest["allow_delete"] is False


def test_partial_collection():
    fetch = make_fetch(
        {1: [{"careRegNo": "001"}]},
        total=868,
    )

    rows, manifest = collect_shelters(fetch=fetch)

    assert len(rows) == 1
    assert manifest["reported_total"] == 868
    assert manifest["collection_status"] == "PARTIAL"
    assert manifest["allow_delete"] is False


def test_duplicate_and_missing_ids():
    fetch = make_fetch(
        {1: [
            {"careRegNo": "001"},
            {"careRegNo": "001"},
            {"careNm": "missing"},
        ]},
        total=3,
    )

    _, manifest = collect_shelters(fetch=fetch)

    assert manifest["duplicate_id_count"] == 1
    assert manifest["missing_id_count"] == 1
    assert manifest["collection_status"] == "PARTIAL"


def test_api_failure():
    fetch = make_fetch({}, total=0, code="22")

    with pytest.raises(RuntimeError):
        collect_shelters(fetch=fetch)


def test_page_limit():
    fetch = make_fetch(
        {1: [{"careRegNo": "001"}]},
        total=1,
    )

    _, manifest = collect_shelters(fetch=fetch, max_pages=1)

    assert manifest["pagination_exhausted"] is False
    assert manifest["collection_status"] == "PARTIAL"


def test_empty_collection():
    fetch = make_fetch({}, total=0)

    rows, manifest = collect_shelters(fetch=fetch)

    assert rows == []
    assert manifest["allow_delete"] is False


def test_multiple_pages():
    fetch = make_fetch(
        {
            1: [{"careRegNo": "001"}],
            2: [{"careRegNo": "002"}],
        },
        total=2,
    )

    rows, manifest = collect_shelters(fetch=fetch, page_size=1)

    assert len(rows) == 2
    assert manifest["pages_requested"] == 3
    assert manifest["collection_status"] == "COMPLETE"
