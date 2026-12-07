import math
import re
from datetime import date


def clean_text(value):
    if value is None:
        return None

    value = str(value).strip()

    return value or None


def clean_phone(value):
    value = clean_text(value)

    if not value or "*" in value or re.fullmatch(r"\d{2,3}-0{3,4}-0{4}", value):
        return None

    return value


def clean_time(value):
    value = clean_text(value)

    if value == "24:00":
        return value

    if value and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        return value

    return None


def clean_date(value):
    try:
        return date.fromisoformat(str(value).strip())
    except (ValueError, TypeError):
        return None


def parse_coordinates(lat, lng):
    if lat is None or lng is None or not str(lat).strip() or not str(lng).strip():
        return None, None, "missing"

    try:
        lat = float(lat)
        lng = float(lng)
    except (ValueError, TypeError):
        return None, None, "invalid"

    if not math.isfinite(lat) or not math.isfinite(lng):
        return None, None, "invalid"

    if not (33 <= lat <= 38.7 and 124.5 <= lng <= 132):
        return None, None, "out_of_range"

    return lat, lng, "range_valid"


def transform_shelter_detail(raw):
    care_reg_no = clean_text(raw.get("careRegNo"))

    if not care_reg_no:
        return None

    lat, lng, coord_status = parse_coordinates(
        raw.get("lat"),
        raw.get("lng"),
    )

    closed_days = clean_text(raw.get("closeDay"))

    if closed_days == "0":
        closed_days = None

    return {
        "care_reg_no": care_reg_no,
        "care_name": clean_text(raw.get("careNm")),
        "care_address": clean_text(raw.get("careAddr")),
        "care_tel": clean_phone(raw.get("careTel")),
        "org_name": clean_text(raw.get("orgNm")),
        "latitude": lat,
        "longitude": lng,
        "facility_type": clean_text(raw.get("divisionNm")),
        "weekday_open_time": clean_time(raw.get("weekOprStime")),
        "weekday_close_time": clean_time(raw.get("weekOprEtime")),
        "weekend_open_time": clean_time(raw.get("weekendOprStime")),
        "weekend_close_time": clean_time(raw.get("weekendOprEtime")),
        "closed_days": closed_days,
        "source_updated_date": clean_date(raw.get("dataStdDt")),
        "coordinate_status": coord_status,
    }
