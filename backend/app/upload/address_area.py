"""Offline, privacy-preserving administrative-area distance lookup."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from functools import lru_cache
from pathlib import Path


DATA = Path(__file__).with_name("geo_data") / "areas.json"


def _fold(value: str) -> str:
    value = "".join(char for char in unicodedata.normalize("NFD", value).casefold()
        if unicodedata.category(char) != "Mn").replace("đ", "d")
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return " ".join(value.split())


def _bare(value: str) -> str:
    return re.sub(r"^(?:tp|thanh pho|tinh|quan|q|huyen|h|thi xa|tx|phuong|p|xa|x)\s+", "", _fold(value))


@lru_cache(maxsize=1)
def _data() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def parse_address_area(address: str) -> tuple[str, float | None, float | None] | None:
    """Return canonical area label and centre, or None when not uniquely identified."""
    folded = _fold(address)
    if not folded:
        return None
    province_matches = [province for province in _data()["provinces"]
        if re.search(rf"(?:^| )(?:(?:tp|thanh pho|tinh) )?{re.escape(_bare(province['name']))}(?: |$)", folded)]
    if len(province_matches) != 1:
        return None
    province = province_matches[0]
    matches = []
    for area in province["areas"]:
        bare = _bare(area["name"])
        prefixes = "(?:quan|q|huyen|h|thi xa|tx|phuong|p|xa|x)"
        if re.search(rf"(?:^| ){prefixes}\.? {re.escape(bare)}(?: |$)", folded):
            matches.append(area)
    unique = {area["name"]: area for area in matches}
    if len(unique) != 1:
        return None
    area = next(iter(unique.values()))
    return f"{province['name']} · {area['name']}", area["lat"], area["lon"]


def haversine_km(origin: tuple[float, float], destination: tuple[float, float]) -> int:
    """Great-circle distance rounded to the nearest whole kilometre."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*origin, *destination))
    delta_lat, delta_lon = lat2 - lat1, lon2 - lon1
    value = math.sin(delta_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2
    return round(6371.0088 * 2 * math.asin(math.sqrt(value)))


def distance_to_hospital(address: str, hospital: str) -> tuple[str, int | None] | None:
    area = parse_address_area(address)
    hospital_key = _fold(hospital)
    hospitals = _data()["hospitals"]
    destination = next((value for key, value in hospitals.items() if _fold(key) in hospital_key), None)
    if area is None:
        return None
    label, lat, lon = area
    if destination is None or lat is None or lon is None:
        return label, None
    return label, haversine_km((lat, lon), tuple(destination))
