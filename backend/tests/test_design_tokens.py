from pathlib import Path
import re
import pytest

CSS_PATH = Path(__file__).resolve().parent.parent / "app" / "web" / "static" / "app.css"


def read_app_css() -> str:
    assert CSS_PATH.exists(), f"app.css not found at {CSS_PATH}"
    return CSS_PATH.read_text(encoding="utf-8")


def get_css_outside_root(css: str) -> str:
    # Remove comments
    css_no_comments = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    # Remove :root { ... }
    css_outside = re.sub(r":root\s*\{[^}]*\}", "", css_no_comments, flags=re.DOTALL)
    return css_outside


def parse_root_variables(css: str) -> dict[str, str]:
    match = re.search(r":root\s*\{([^}]+)\}", css)
    assert match, ":root selector not found in CSS"
    root_body = match.group(1)
    variables: dict[str, str] = {}
    for line in root_body.splitlines():
        line = line.strip()
        if not line or line.startswith("/*"):
            continue
        if ":" in line:
            var_name, var_value = line.split(":", 1)
            var_name = var_name.strip()
            var_value = var_value.rstrip(";").strip()
            if var_name.startswith("--"):
                variables[var_name] = var_value
    return variables


def hex_to_rgb(hex_str: str) -> tuple[float, float, float]:
    hex_clean = hex_str.strip().lstrip("#")
    if len(hex_clean) == 3:
        hex_clean = "".join(c * 2 for c in hex_clean)
    r = int(hex_clean[0:2], 16) / 255.0
    g = int(hex_clean[2:4], 16) / 255.0
    b = int(hex_clean[4:6], 16) / 255.0
    return r, g, b


def relative_luminance(r: float, g: float, b: float) -> float:
    def channel_lum(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel_lum(r) + 0.7152 * channel_lum(g) + 0.0722 * channel_lum(b)


def contrast_ratio(hex1: str, hex2: str) -> float:
    l1 = relative_luminance(*hex_to_rgb(hex1))
    l2 = relative_luminance(*hex_to_rgb(hex2))
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def test_root_tokens_defined():
    tokens = parse_root_variables(read_app_css())
    expected_tokens = {
        "--ground": "#F3F6FA",
        "--surface": "#FFFFFF",
        "--line": "#E1E8F1",
        "--line-strong": "#CBD6E3",
        "--ink": "#0E1A2B",
        "--ink-2": "#435369",
        "--ink-3": "#5E6E84",
        "--blue": "#0B5CAD",
        "--blue-600": "#094E94",
        "--blue-50": "#EAF2FC",
        "--blue-100": "#D5E5F8",
        "--mint": "#0E9F8F",
        "--mint-50": "#E3F6F3",
        "--amber": "#B86E00",
        "--amber-50": "#FDF1DD",
        "--coral": "#C93C3F",
        "--coral-50": "#FCE9E9",
        "--radius": "12px",
        "--radius-sm": "8px",
    }
    for token, expected_val in expected_tokens.items():
        assert token in tokens, f"Token {token} missing from :root"
        assert tokens[token].upper() == expected_val.upper(), (
            f"Token {token} has value '{tokens[token]}', expected '{expected_val}'"
        )
    assert "--shadow" in tokens, "--shadow token missing from :root"
    assert "--font" in tokens, "--font token missing from :root"


def test_aliases_defined():
    tokens = parse_root_variables(read_app_css())
    expected_aliases = {
        "--bg": "var(--ground)",
        "--card": "var(--surface)",
        "--muted": "var(--ink-3)",
        "--primary": "var(--blue)",
        "--soft": "var(--blue-50)",
        "--ok": "var(--mint)",
        "--ok-bg": "var(--mint-50)",
        "--warn": "var(--amber)",
        "--warn-bg": "var(--amber-50)",
        "--neutral": "var(--ink-2)",
        "--neutral-bg": "var(--unk-50)",
        "--focus": "var(--blue)",
    }
    for alias, target in expected_aliases.items():
        assert alias in tokens, f"Alias {alias} missing from :root"
        assert tokens[alias] == target, f"Alias {alias} points to '{tokens[alias]}', expected '{target}'"


def test_type_scale_defined():
    tokens = parse_root_variables(read_app_css())
    expected_scale = {
        "--fs-xs": "12px",
        "--fs-sm": "13px",
        "--fs-md": "15px",
        "--fs-lg": "18px",
        "--fs-xl": "24px",
    }
    for scale_token, expected_val in expected_scale.items():
        assert scale_token in tokens, f"Type scale token {scale_token} missing from :root"
        assert tokens[scale_token] == expected_val, (
            f"Type scale {scale_token} has value '{tokens[scale_token]}', expected '{expected_val}'"
        )


def test_no_disallowed_hex_outside_root():
    css_outside = get_css_outside_root(read_app_css())
    hex_literals = re.findall(
        r"(?<![\w-])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b",
        css_outside,
    )
    disallowed = [h for h in hex_literals if h.lower() not in {"#fff", "#ffffff"}]
    assert not disallowed, f"Disallowed hex literals found outside :root in app.css: {disallowed}"


def test_no_disallowed_border_radius_outside_root():
    css_outside = get_css_outside_root(read_app_css())
    radius_declarations = re.findall(r"border-radius\s*:\s*([^;]+);", css_outside)
    assert radius_declarations, "Expected at least one border-radius declaration in app.css"

    disallowed = []
    for val in radius_declarations:
        cleaned = val.strip()
        if "var(--radius" in cleaned or cleaned == "999px" or cleaned == "50%":
            continue
        disallowed.append(cleaned)
    assert not disallowed, f"Disallowed border-radius values found outside :root in app.css: {disallowed}"


def test_wcag_contrast_ratios():
    tokens = parse_root_variables(read_app_css())
    ink = tokens["--ink"]
    ink2 = tokens["--ink-2"]
    ink3 = tokens["--ink-3"]
    blue = tokens["--blue"]
    surface = tokens["--surface"]
    ground = tokens["--ground"]

    assert contrast_ratio(ink, surface) >= 4.5, f"Contrast of --ink ({ink}) on --surface ({surface}) < 4.5"
    assert contrast_ratio(ink, ground) >= 4.5, f"Contrast of --ink ({ink}) on --ground ({ground}) < 4.5"
    assert contrast_ratio(ink2, surface) >= 4.5, f"Contrast of --ink-2 ({ink2}) on --surface ({surface}) < 4.5"
    assert contrast_ratio(ink2, ground) >= 4.5, f"Contrast of --ink-2 ({ink2}) on --ground ({ground}) < 4.5"
    assert contrast_ratio(ink3, surface) >= 4.5, f"Contrast of --ink-3 ({ink3}) on --surface ({surface}) < 4.5"
    assert contrast_ratio(ink3, ground) >= 4.5, f"Contrast of --ink-3 ({ink3}) on --ground ({ground}) < 4.5"
    assert contrast_ratio(blue, surface) >= 4.5, f"Contrast of --blue ({blue}) on --surface ({surface}) < 4.5"
