from rebom.storage.cleaning.shelter_coordinate_quality import (
    clean_address,
    canonical,
    valid,
    distance_m,
)


def reference_coordinates(proof):
    source = proof.get("reference_source", "kakao")

    if source == "kakao":
        return (
            proof.get("kakao_latitude"),
            proof.get("kakao_longitude"),
        )

    if source == "public_data":
        return (
            proof.get("reference_latitude"),
            proof.get("reference_longitude"),
        )

    return None, None


def propose_coordinate_recovery(rows, evidence, threshold_m=100):
    if not 0 < threshold_m <= 100:
        raise ValueError("INVALID_RECOVERY_THRESHOLD")

    accepted = []
    blocked = []

    for row in rows:
        key = row["care_reg_no"]
        proof = evidence.get(key)

        if row.get("coordinate_status") != "coordinate_conflict":
            continue

        if not proof:
            blocked.append((key, "NO_EVIDENCE"))
            continue

        address, reason = clean_address(
            row.get("care_address") or ""
        )

        if (
            reason
            or proof.get("api_error") != ""
            or proof.get("match_count") != 1
            or proof.get("address_check") != "MATCH"
            or canonical(address) != canonical(
                proof.get("query_address") or ""
            )
        ):
            blocked.append((key, "ADDRESS_NOT_VERIFIED"))
            continue

        lat = row.get("latitude")
        lng = row.get("longitude")
        ref_lat, ref_lng = reference_coordinates(proof)

        coords = (lat, lng, ref_lat, ref_lng)

        if (
            any(v is None for v in coords)
            or not valid(lat, lng)
            or not valid(ref_lat, ref_lng)
        ):
            blocked.append((key, "INVALID_COORDINATE"))
            continue

        if (
            proof.get("latitude") != lat
            or proof.get("longitude") != lng
        ):
            blocked.append((key, "SOURCE_CHANGED"))
            continue

        distance = distance_m(lat, lng, ref_lat, ref_lng)

        if distance > threshold_m:
            blocked.append((key, "DISTANCE_EXCEEDED"))
            continue

        accepted.append((row, address, distance))

    address_refs = {}

    for row, address, _ in accepted:
        proof = evidence[row["care_reg_no"]]
        address_refs.setdefault(address, set()).add(
            reference_coordinates(proof)
        )

    recovered = []

    for row, address, distance in accepted:
        if len(address_refs[address]) != 1:
            blocked.append((
                row["care_reg_no"],
                "REFERENCE_CONFLICT",
            ))
            continue

        peers = [
            other
            for other, addr, _ in accepted
            if addr == address
        ]

        for other in rows:
            if other.get("coordinate_status") != "range_valid":
                continue

            other_address, reason = clean_address(
                other.get("care_address") or ""
            )

            if reason or other_address != address:
                continue

            other_lat = other.get("latitude")
            other_lng = other.get("longitude")

            if (
                other_lat is None
                or other_lng is None
                or not valid(other_lat, other_lng)
            ):
                blocked.append((
                    row["care_reg_no"],
                    "INVALID_EXISTING_PEER",
                ))
                peers = None
                break

            peers.append(other)

        if peers is None:
            continue

        if any(
            distance_m(
                row["latitude"], row["longitude"],
                other["latitude"], other["longitude"],
            ) > threshold_m
            for other in peers
        ):
            blocked.append((
                row["care_reg_no"],
                "PEER_CONFLICT"
            ))
            continue

        recovered.append({
            "care_reg_no": row["care_reg_no"],
            "care_address": row["care_address"],
            "latitude": row["latitude"],
            "longitude": row["longitude"],
            "distance_m": round(distance, 2),
            "proposed_status": "range_valid",
        })

    return {
        "recovery_candidates": recovered,
        "blocked": blocked,
    }
