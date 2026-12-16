"""The interface palette is pinned, not whatever the CSS framework currently ships.

Tailwind 4 replaced its palette with a retuned OKLCH one (`slate-400` is `#90a1b9` instead of `#94a3b8`).
DESIGN.md documents the values the interface was designed and contrast-checked against, so the palette lives
in tailwind.config.js as data. A change to those values is a design decision and has to fail here first.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = (ROOT / "tailwind.config.js").read_text(encoding="utf-8")

# One anchor per palette plus the shades DESIGN.md names: ledger-black, ledger-slate, text, text-muted, ...
ANCHORS = {
    ("slate", 200): "#e2e8f0",
    ("slate", 400): "#94a3b8",
    ("slate", 900): "#0f172a",
    ("slate", 950): "#020617",
    ("sky", 400): "#38bdf8",
    ("violet", 500): "#8b5cf6",
    ("rose", 300): "#fda4af",
    ("amber", 500): "#f59e0b",
    ("emerald", 500): "#10b981",
    ("orange", 500): "#f97316",
}


def palette() -> dict[str, dict[int, str]]:
    block = re.search(r"const PALETTE = \{(.*?)\n\};", CONFIG, re.S).group(1)
    return {
        name: {int(shade): value for shade, value in re.findall(r"(\d+): '(#[0-9a-f]{6})'", body)}
        for name, body in re.findall(r"(\w+): \{(.*?)\}", block, re.S)
    }


def test_config_does_not_import_the_framework_palette():
    # `require('tailwindcss/colors')` would follow the framework and silently restyle the interface.
    assert "require('tailwindcss/colors')" not in CONFIG


def test_palette_keeps_the_documented_values():
    found = palette()
    for (name, shade), expected in ANCHORS.items():
        assert found[name][shade] == expected, (name, shade)


def test_every_palette_has_the_full_scale():
    # The light theme inverts the scale (50 <-> 950), so a missing shade would only break there.
    shades = {50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950}
    for name, values in palette().items():
        assert set(values) == shades, name


def test_faint_text_and_white_come_from_the_config():
    faint = re.findall(r"'(#[0-9a-f]{6})'", re.search(r"const FAINT_TEXT = \{(.*?)\};", CONFIG, re.S).group(1))
    assert faint == ["#7183a0", "#5c6b82"]  # DESIGN.md: text-faint, light-text-faint
    white = re.search(r"vars\['--white'\] = theme === 'dark' \? '(#\w{6})' : '(#\w{6})'", CONFIG).groups()
    assert white == ("#ffffff", "#0f172a")
