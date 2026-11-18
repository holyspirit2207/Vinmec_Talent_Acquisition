import pytest

from app.upload.address_area import distance_to_hospital, haversine_km, parse_address_area


@pytest.mark.parametrize(("address", "label"), [
    ("12 phố A, Q. Cầu Giấy, TP. Hà Nội", "Hà Nội · Cầu Giấy"),
    ("Q Cau Giay, Ha Noi", "Hà Nội · Cầu Giấy"),
    ("Quận 1, TP Hồ Chí Minh", "Hồ Chí Minh · 1"),
    ("Q. 3, Tp. Hồ Chí Minh", "Hồ Chí Minh · 3"),
    ("H. Gia Lâm, Hà Nội", "Hà Nội · Gia Lâm"),
    ("Huyen Dong Anh, Ha Noi", "Hà Nội · Đông Anh"),
    ("TX. Sơn Tây, Hà Nội", "Hà Nội · Sơn Tây"),
    ("Thi xa Son Tay, TP Ha Noi", "Hà Nội · Sơn Tây"),
    ("P. Cầu Giấy, Hà Nội", "Hà Nội · Cầu Giấy"),
    ("Phường Bến Thành, Hồ Chí Minh", "Hồ Chí Minh · Bến Thành"),
    ("X. Bát Tràng, Hà Nội", "Hà Nội · Bát Tràng"),
    ("Xa Bat Trang, Ha Noi", "Hà Nội · Bát Tràng"),
    ("P. Hải Châu, Đà Nẵng", "Đà Nẵng · Hải Châu"),
    ("Phuong Hong Gai, Quang Ninh", "Quảng Ninh · Hồng Gai"),
    ("Q. Ngô Quyền, Hải Phòng", "Hải Phòng · Ngô Quyền"),
    ("H. Phú Quốc, Kiên Giang", "Kiên Giang · Phú Quốc"),
    ("P. Nha Trang, Khánh Hòa", "Khánh Hòa · Nha Trang"),
    ("H. Hòa Vang, Đà Nẵng", "Đà Nẵng · Hòa Vang"),
    ("P. Tây Hồ, Hà Nội", "Hà Nội · Tây Hồ"),
    ("Quan Ba Dinh, Ha Noi", "Hà Nội · Ba Đình"),
    ("12 Nguyễn Huệ, P. Bến Nghé, Q.1, TP.HCM", "Hồ Chí Minh · 1"),
    ("So 3 duong Tran Phu, phuong Loc Tho, TP Nha Trang, Khanh Hoa", "Khánh Hòa · Nha Trang"),
    ("Cau Giay, Ha Noi", "Hà Nội · Cầu Giấy"),
    ("P. Bến Thành, TPHCM", "Hồ Chí Minh · Bến Thành"),
    ("P. Bến Thành, HCM", "Hồ Chí Minh · Bến Thành"),
])
def test_old_and_new_area_formats(address, label):
    assert parse_address_area(address)[0] == label


@pytest.mark.parametrize("address", [
    "đường Không Có Thật, Hà Nội", "Q. Cau Giay", "Cầu Giấyy, Hà Nội",
    "P. Cầu Giấy, P. Tây Hồ, Hà Nội", "", "Hà Nội",
])
def test_unknown_ambiguous_and_typo_are_not_guessed(address):
    assert parse_address_area(address) is None


def test_haversine_expected_values_and_rounding():
    assert haversine_km((0, 0), (0, 1)) == 111
    assert haversine_km((21.029, 105.803), (20.9971, 105.8683)) == 8
    assert distance_to_hospital("P. Cầu Giấy, Hà Nội", "Vinmec Times City") == (
        "Hà Nội · Cầu Giấy", 8)
    assert distance_to_hospital("P. Cầu Giấy, Hà Nội", "Unknown hospital") == (
        "Hà Nội · Cầu Giấy", None)


def test_legacy_district_centre_is_derived_from_successor_wards():
    area = parse_address_area("45 Lê Lợi, Quận 1, Thành phố Hồ Chí Minh")
    assert area == ("Hồ Chí Minh · 1", 10.775, 106.693)


@pytest.mark.parametrize(("hospital", "expected"), [
    ("Vinmec Times City", 8),
    ("Vinmec Central Park", 1142),
    ("Vinmec Nha Trang", 1049),
    ("Vinmec Cần Thơ", 1222),
    ("Vinmec Hải Phòng", 90),
    ("Vinmec Ocean Park 2 HN (SẮP HOẠT ĐỘNG)", 17),
])
def test_every_live_hospital_option_has_its_own_centre(hospital, expected):
    assert distance_to_hospital("P. Cầu Giấy, Hà Nội", hospital) == (
        "Hà Nội · Cầu Giấy", expected)


def test_hospital_names_do_not_use_substring_fallback():
    assert distance_to_hospital("P. Cầu Giấy, Hà Nội", "Vinmec Ocean Park") == (
        "Hà Nội · Cầu Giấy", None)


def test_short_address_forms_and_aliases():
    full = distance_to_hospital("12 Đường Minh Họa, Quận 3, Hồ Chí Minh", "Vinmec Times City")
    assert full == ("Hồ Chí Minh · 3", None)
    assert distance_to_hospital("12 Đường Minh Họa, Q3, TP HCM", "Vinmec Times City") == full
    assert distance_to_hospital("5 Đường Minh Họa, Q.3, SG", "Vinmec Times City") == full
    assert parse_address_area("Cầu Giấy, HN") == ("Hà Nội · Cầu Giấy", 21.029, 105.803)
    assert parse_address_area("P5") is None
    assert parse_address_area("P.5") is None
    for q3 in ("Q3, TP HCM", "Q.3, TP HCM", "Q 3, TP HCM", "q3, TP HCM"):
        assert parse_address_area(q3)[0] == "Hồ Chí Minh · 3"
    assert parse_address_area("P5, TP HCM")[0] == "Hồ Chí Minh · 5"
    assert parse_address_area("P.5, TP HCM")[0] == "Hồ Chí Minh · 5"
    assert parse_address_area("5 Đường Minh Họa, Q.3, Sài Gòn")[0] == "Hồ Chí Minh · 3"
    assert parse_address_area("5 Đường Minh Họa, Q.3, Sai Gon")[0] == "Hồ Chí Minh · 3"
    assert parse_address_area("D3, TP HCM") is None
    assert parse_address_area("Sài Gòn") is None
    assert parse_address_area("HN") is None
    assert parse_address_area("SG") is None
