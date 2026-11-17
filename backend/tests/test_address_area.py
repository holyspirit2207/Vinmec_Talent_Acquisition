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
