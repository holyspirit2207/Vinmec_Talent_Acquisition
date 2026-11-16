from app.ai.fit_estimate import calculate_fit_estimate


def _criteria(*weights):
    return tuple({"id": f"c{index}", "label": f"C {index}", "weight": weight}
        for index, weight in enumerate(weights))


def _ratings(*values):
    return tuple({"id": f"c{index}", "rating": value,
        "evidence": {"text": f"q{index}"}} for index, value in enumerate(values))


def test_all_met_is_100_percent():
    result = calculate_fit_estimate(_criteria(60, 40), _ratings("met", "met"))
    assert result["percent"] == 100 and result["coverage"] == 1


def test_mixed_weighted_known_average():
    assert calculate_fit_estimate(_criteria(60, 40),
        _ratings("partly", "not_met"))["percent"] == 30


def test_all_unknown_has_reason():
    result = calculate_fit_estimate(_criteria(60, 40), _ratings("unknown", "unknown"))
    assert result["percent"] is None and result["reason"] == "Chưa đủ dữ liệu"


def test_exact_sixty_percent_coverage_computes():
    result = calculate_fit_estimate(_criteria(60, 40), _ratings("met", "unknown"))
    assert result["coverage"] == .6 and result["percent"] == 100


def test_below_sixty_percent_hides_percent():
    result = calculate_fit_estimate(_criteria(59, 41), _ratings("met", "unknown"))
    assert result["coverage"] == .59 and result["percent"] is None


def test_dropped_rating_is_unknown():
    result = calculate_fit_estimate(_criteria(100), ({"id": "other", "rating": "met"},))
    assert result["criteria"][0]["rating"] == "unknown"


def test_forced_unknown_does_not_contribute_weight():
    result = calculate_fit_estimate(_criteria(100), _ratings("unknown"))
    assert result["coverage"] == 0 and result["criteria"][0]["quote"] == ""


def test_located_form_quote_supports_fit_but_unsafe_quote_has_no_coverage():
    import json
    from app.ai.output_policy import validate_model_output

    criteria = _criteria(100)
    safe = "Đào tạo: Đại học Y Minh Họa"
    unsafe = "Đánh giá: 85%"
    for quote, coverage, percent in ((safe, 1, 100), (unsafe, 0, None)):
        output = json.dumps({"summary": "Ứng viên ứng tuyển vị trí Bác sĩ cấp cứu",
            "evidence": [{"text": safe}], "confidence": .8,
            "uncertainty": "Cần xác minh kinh nghiệm",
            "criteria": [{"id": "c0", "rating": "met", "evidence": {"text": quote}}],
            "notes": {"strengths": [], "gaps": [], "verify": []}})
        payload = validate_model_output(output, criteria, safe + ". " + unsafe).payload()
        result = calculate_fit_estimate(criteria, tuple(payload["criteria"]))
        assert result["coverage"] == coverage
        assert result["percent"] == percent
