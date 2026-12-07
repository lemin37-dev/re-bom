from rebom.serving.schemas import shelter_of


def test_missing_region_with_consistent_address():
    shelter = shelter_of({
        "careAddr": "경상북도 안동시",
        "_careSido": None,
        "_careAddressConsistent": True,
    })

    assert shelter.sido == "경상북도"


def test_legacy_region_with_consistent_address():
    shelter = shelter_of({
        "careAddr": "전라북도 익산시",
        "_careSido": None,
        "_careAddressConsistent": True,
    })

    assert shelter.sido == "전북특별자치도"


def test_conflicting_address_does_not_fallback():
    shelter = shelter_of({
        "careAddr": "경상북도 안동시",
        "_careSido": None,
        "_careAddressConsistent": False,
    })

    assert shelter.sido is None


def test_existing_region_preserved():
    shelter = shelter_of({
        "careAddr": "강원도 춘천시",
        "_careSido": "강원특별자치도",
        "_careAddressConsistent": True,
    })

    assert shelter.sido == "강원특별자치도"


def test_address_only_fallback():
    shelter = shelter_of({
        "careAddr": "경기도 수원시",
    })

    assert shelter.sido == "경기도"
