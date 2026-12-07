from rebom.serving.schemas import shelter_of


ADDRESS = "\uc804\ub77c\ubd81\ub3c4 \uc804\uc8fc\uc2dc"
REGION = "\uc804\ubd81\ud2b9\ubcc4\uc790\uce58\ub3c4"


def test_api_uses_silver_region():
    shelter = shelter_of({
        "careAddr": ADDRESS,
        "_careSido": REGION,
    })
    assert shelter.sido == REGION
    assert shelter.addr == ADDRESS


def test_api_preserves_unknown_region():
    shelter = shelter_of({
        "careAddr": ADDRESS,
        "_careSido": None,
    })
    assert shelter.sido is None
    assert shelter.addr == ADDRESS


def test_sample_without_region_keeps_legacy_behavior():
    shelter = shelter_of({"careAddr": ADDRESS})
    assert shelter.sido == ADDRESS.split()[0]


def test_api_preserves_district():
    shelter = shelter_of({
        "careAddr": ADDRESS,
        "_careSido": REGION,
    })
    assert shelter.sigungu == ADDRESS.split()[1]
