import json
from pathlib import Path
import re

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.upload.completeness import (
    CompletenessConfigError, HEALTH_EXCEPTIONS, PHOTO_TRAITS, PROTECTED_TRAITS, _fold_fit, load_rules,
    serializable_rules, validate_rules,
)
from app.upload.rules_store import RulesStore, RulesStoreError


def criterion(identifier="clinical_experience", label="Kinh nghiệm lâm sàng", description="Phù hợp vị trí", weight=100):
    return {"id": identifier, "label": label, "description": description, "weight": weight}


def rule(criteria=None):
    value = {"required": ["cv"], "optional": [], "min_experience_years": None, "min_education": None}
    if criteria is not None:
        value["fit_criteria"] = criteria
    return value


def config(criteria=None):
    return {"blocks": {}, "positions": {"Điều dưỡng": rule(criteria)}, "aliases": {}}


def client(tmp_path, *, writable=True):
    app = create_app(Settings(data_dir=tmp_path / "data", ui_real_data_enabled=writable))
    async def local(scope, receive, send):
        if scope["type"] == "http": scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    return TestClient(local, base_url="http://127.0.0.1:8000")


def test_valid_fit_criteria_is_immutable_and_serializable():
    criteria = [criterion(weight=40), criterion("specialty_match", "Chuyên khoa phù hợp", weight=30),
        criterion("cv_consistency", "CV nhất quán", weight=30)]
    rules = validate_rules(config(criteria))
    assert tuple(item["weight"] for item in rules["positions"]["Điều dưỡng"]["fit_criteria"]) == (40, 30, 30)
    assert serializable_rules(rules)["positions"]["Điều dưỡng"]["fit_criteria"] == criteria


@pytest.mark.parametrize(("criteria", "code"), [
    ([criterion(weight=99)], "fit_weights_not_100"),
    ([criterion(weight=50), criterion(weight=50)], "fit_duplicate_id"),
    ([criterion(identifier="X")], "fit_invalid"),
    ([criterion()] * 9, "fit_invalid"),
])
def test_invalid_shape_has_coded_reason(criteria, code):
    with pytest.raises(CompletenessConfigError, match=code):
        validate_rules(config(criteria))


@pytest.mark.parametrize("label", [
    "Ảnh ứng viên", "Ảnh", "Sức khỏe", "Sức khỏe tốt", "Health", "Good health",
    "Ảnh chân dung đẹp", "Tình trạng sức khỏe tốt", "Độ tuổi 25-30", "Giới tính nữ",
    "Đã kết hôn", "Medical history", "Ảnh thẻ", "Ảnh cá nhân", "Hình ảnh cá nhân",
    "Hình ảnh ứng viên", "Hình ảnh",
])
def test_protected_traits_are_rejected_accent_insensitively(label):
    with pytest.raises(CompletenessConfigError, match="fit_protected_trait"):
        validate_rules(config([criterion(label=label)]))


@pytest.mark.parametrize("label", [
    "Trình độ tiếng Anh", "Kinh nghiệm chăm sóc sức khỏe cộng đồng", "Healthcare experience",
    "Public health background", "Anh văn giao tiếp", "KTV chẩn đoán hình ảnh",
    "Bảo vệ sức khỏe nhân viên", "Giáo dục sức khỏe", "Health care experience",
    "Health service management", "Health services management", "Health education",
    "Occupational health", "Healthy teamwork", "Phototherapy experience",
])
def test_job_relevant_terms_are_not_false_positives(label):
    rules = validate_rules(config([criterion(label=label)]))
    assert rules["positions"]["Điều dưỡng"]["fit_criteria"][0]["weight"] == 100


def test_client_protected_terms_equal_server_terms():
    source = (Path(__file__).parents[1] / "app/web/static/app.js").read_text(encoding="utf-8")
    for name, expected in (
        ("protectedTerms", PROTECTED_TRAITS),
        ("photoTerms", PHOTO_TRAITS),
        ("healthExceptions", HEALTH_EXCEPTIONS),
    ):
        match = re.search(rf"const {name} = (\[.*?\]);", source, re.DOTALL)
        assert match is not None
        assert tuple(json.loads(match.group(1))) == expected
    assert _fold_fit("Đ") == "d"
    assert '.replaceAll("đ", "d")' in source


def test_protected_trait_in_description_is_rejected():
    with pytest.raises(CompletenessConfigError, match="fit_protected_trait"):
        validate_rules(config([criterion(label="Kinh nghiệm", description="Sức khỏe tốt")]))


def test_legacy_file_without_fit_criteria_loads_unchanged(tmp_path):
    legacy = config()
    (tmp_path / "completeness_rules.json").write_text(json.dumps(legacy), encoding="utf-8")
    loaded = serializable_rules(load_rules(tmp_path))
    assert loaded["positions"] == legacy["positions"]
    assert loaded["aliases"] == legacy["aliases"]
    assert "fit_criteria" not in loaded["positions"]["Điều dưỡng"]


def test_store_preserves_fit_error_code(tmp_path):
    with pytest.raises(RulesStoreError, match="fit_weights_not_100") as error:
        RulesStore(tmp_path).replace(json.dumps(config([criterion(weight=90)])).encode())
    assert error.value.code == "fit_weights_not_100"


def test_api_put_get_round_trips_fit_criteria(tmp_path):
    api = client(tmp_path); payload = config([criterion()])
    put = api.put("/api/rules", json=payload)
    assert put.status_code == 200 and put.json()["rules"]["positions"]["Điều dưỡng"]["fit_criteria"] == payload["positions"]["Điều dưỡng"]["fit_criteria"]
    get = api.get("/api/rules")
    assert get.status_code == 200 and get.json()["read_only"] is False
    assert get.json()["rules"]["positions"]["Điều dưỡng"]["fit_criteria"] == payload["positions"]["Điều dưỡng"]["fit_criteria"]


def test_demo_mode_allows_get_but_refuses_put(tmp_path):
    api = client(tmp_path, writable=False)
    assert api.get("/api/rules").json()["read_only"] is True
    response = api.put("/api/rules", json=config([criterion()]))
    assert response.status_code == 403 and response.json() == {"error": {"code": "rules_read_only"}}
    assert not (tmp_path / "data" / "completeness_rules.json").exists()


def test_defaults_include_pending_hr_fit_criteria_for_role_groups():
    defaults = json.loads((Path(__file__).parents[1] / "app/upload/completeness_defaults.json").read_text(encoding="utf-8"))
    assert defaults["status"] == "pending_hr_confirmation"
    assert {"Bác sĩ", "Điều dưỡng/KTV/Hộ sinh", "Dược sĩ", "Khối Phi Y tế"} <= defaults["blocks"].keys()
    validate_rules(defaults, defaults=True)
