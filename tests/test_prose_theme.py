"""Markdown text (event details) stays readable in both themes; diagrams follow the theme."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
INPUT_CSS = (ROOT / "chronicle" / "static" / "input.css").read_text(encoding="utf-8")
CONFIG = (ROOT / "tailwind.config.js").read_text(encoding="utf-8")

# The palette is read from tailwind.config.js, so this test follows a colour change instead of keeping a second
# copy of it. The theme switch mirrors the scale (50 <-> 950, 300 <-> 700, ...), slate-500 has its own value per
# theme, and white is slate-900 in the light theme.
INVERTED = {50: 950, 100: 900, 200: 800, 300: 700, 400: 600, 500: 500, 600: 400, 700: 300, 800: 200, 900: 100, 950: 50}

TEXT_ROLES = ["body", "lead", "links", "headings", "bold", "counters", "quotes", "captions", "code", "pre-code"]


def palettes() -> dict[str, dict[int, str]]:
    block = re.search(r"const PALETTE = \{(.*?)\n\};", CONFIG, re.S).group(1)
    return {
        name: {int(shade): value for shade, value in re.findall(r"(\d+): '(#[0-9a-f]{6})'", body)}
        for name, body in re.findall(r"(\w+): \{(.*?)\}", block, re.S)
    }


def faint_text() -> dict[str, str]:
    block = re.search(r"const FAINT_TEXT = \{(.*?)\};", CONFIG, re.S).group(1)
    dark, light = re.findall(r"'(#[0-9a-f]{6})'", block)
    return {"dark": dark, "light": light}


def theme_white() -> dict[str, str]:
    dark, light = re.search(r"vars\['--white'\] = theme === 'dark' \? '(#\w{6})' : '(#\w{6})'", CONFIG).groups()
    return {"dark": dark, "light": light}


def prose_variables() -> dict[str, tuple[str, int | None]]:
    block = re.search(r":root:root \.prose-chronicle \{(.*?)\n\}", INPUT_CSS, re.S).group(1)
    found = {}
    for role, name, shade in re.findall(r"--tw-prose-([\w-]+): var\(--(\w+)(?:-(\d+))?\);", block):
        found[role] = (name, int(shade) if shade else None)
    return found


def colour(name: str, shade: int | None, theme: str) -> str:
    if name == "white":
        return theme_white()[theme]
    if name == "slate" and shade == 500:
        return faint_text()[theme]
    return palettes()[name][shade if theme == "dark" else INVERTED[shade]]


def luminance(hex_value: str) -> float:
    hex_value = hex_value.lstrip("#")
    channels = [int(hex_value[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("role", TEXT_ROLES)
def test_prose_text_has_enough_contrast_on_the_page(role, theme):
    name, shade = prose_variables()[role]
    page = colour("slate", 950, theme)
    assert contrast(colour(name, shade, theme), page) >= 4.5, (role, theme)


def test_templates_do_not_use_the_fixed_light_prose_invert():
    # prose-invert has fixed light colours: unreadable on the light theme
    for template in (ROOT / "chronicle" / "templates").glob("*.html"):
        assert "prose-invert" not in template.read_text(encoding="utf-8"), template.name


def test_event_details_and_dashboard_use_the_themed_prose_class():
    assert 'class="prose prose-chronicle' in (ROOT / "chronicle" / "templates" / "event.html").read_text(encoding="utf-8")
    assert "prose prose-chronicle" in (ROOT / "chronicle" / "templates" / "dashboard.html").read_text(encoding="utf-8")


def test_diagrams_follow_the_interface_theme():
    script = (ROOT / "chronicle" / "static" / "diagrams.js").read_text(encoding="utf-8")
    assert 'theme: "base"' in script and "themeVariables" in script  # the interface's own palette, not mermaid's
    assert 'attributeFilter: ["data-theme"]' in script  # a theme change redraws what is on the page
    assert "document.documentElement.dataset.theme" in script and "prefers-color-scheme: light" in script
