"""Colours and stylesheet loading for the light and dark themes.

`Style/app_style.css` is a template: each `{{name}}` token is replaced with
the colour from the palette of the selected theme.
"""

import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STYLESHEET_PATH = PROJECT_ROOT / "Style" / "app_style.css"
THEMES = ("light", "dark")
DEFAULT_THEME = "light"

LIGHT = {
    "bg": "#F3F6FB",
    "surface": "#FFFFFF",
    "subtle": "#F1F5F9",
    "subtle_hover": "#E2E8F0",
    "border": "#E2E8F0",
    "border_strong": "#CBD5E1",
    "divider": "#EEF2F7",
    "text": "#0F172A",
    "label": "#334155",
    "muted": "#64748B",
    "soft": "#94A3B8",
    "sidebar": "#0E1B33",
    "sidebar_hover": "#1A2C4D",
    "sidebar_border": "#2A3D61",
    "sidebar_border_hover": "#3B5380",
    "sidebar_divider": "#223454",
    "sidebar_text": "#B9C6DE",
    "sidebar_muted": "#8FA3C4",
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "primary_pressed": "#1E40AF",
    "primary_disabled": "#93C5FD",
    "on_primary": "#FFFFFF",
    "total_from": "#1E3A8A",
    "total_to": "#2563EB",
    "total_label": "#BFDBFE",
    "total_sub": "#C7D7FE",
    "auth_from": "#0B1B3B",
    "auth_to": "#1E40AF",
    "auth_text": "#C7D5F2",
    "auth_feature": "#DCE7FB",
    "auth_foot": "#8FA3C4",
    "badge_blue_bg": "#DBEAFE",
    "badge_blue_text": "#1D4ED8",
    "badge_green_bg": "#DCFCE7",
    "badge_green_text": "#15803D",
    "badge_gray_bg": "#E2E8F0",
    "badge_gray_text": "#475569",
    "badge_red_bg": "#FEE2E2",
    "badge_red_text": "#B91C1C",
    "success_bg": "#DCFCE7",
    "success_text": "#15803D",
    "error_bg": "#FEE2E2",
    "error_text": "#B91C1C",
    "info_bg": "#DBEAFE",
    "info_text": "#1D4ED8",
    "secondary_text": "#1E293B",
    "secondary_hover": "#F1F5F9",
    "secondary_border": "#CBD5E1",
    "secondary_hover_border": "#94A3B8",
    "danger_bg": "#FEF2F2",
    "danger_text": "#B91C1C",
    "danger_border": "#FECACA",
    "danger_hover_bg": "#FEE2E2",
    "danger_hover_border": "#FCA5A5",
    "input_disabled": "#F1F5F9",
    "disabled_text": "#94A3B8",
    "selection_bg": "#BFDBFE",
    "scrollbar": "#CBD5E1",
    "scrollbar_hover": "#94A3B8",
    "positive": "#15803D",
    "negative": "#B91C1C",
    "table_header": "#F8FAFC",
    "table_line": "#F1F5F9",
}

DARK = {
    "bg": "#0B1220",
    "surface": "#111A2E",
    "subtle": "#17233B",
    "subtle_hover": "#1F2D47",
    "border": "#1F2D47",
    "border_strong": "#2C3E60",
    "divider": "#1B2942",
    "text": "#E6EDF8",
    "label": "#CBD5E1",
    "muted": "#94A3B8",
    "soft": "#64748B",
    "sidebar": "#070E1B",
    "sidebar_hover": "#14213A",
    "sidebar_border": "#1E2F4D",
    "sidebar_border_hover": "#2C3E60",
    "sidebar_divider": "#18263F",
    "sidebar_text": "#B9C6DE",
    "sidebar_muted": "#7C90B0",
    "primary": "#3B82F6",
    "primary_hover": "#2563EB",
    "primary_pressed": "#1D4ED8",
    "primary_disabled": "#1E3A8A",
    "on_primary": "#FFFFFF",
    "total_from": "#1E3A8A",
    "total_to": "#3B82F6",
    "total_label": "#BFDBFE",
    "total_sub": "#C7D7FE",
    "auth_from": "#060F24",
    "auth_to": "#16307A",
    "auth_text": "#C7D5F2",
    "auth_feature": "#DCE7FB",
    "auth_foot": "#8FA3C4",
    "badge_blue_bg": "#1E3A8A",
    "badge_blue_text": "#BFDBFE",
    "badge_green_bg": "#14532D",
    "badge_green_text": "#BBF7D0",
    "badge_gray_bg": "#334155",
    "badge_gray_text": "#CBD5E1",
    "badge_red_bg": "#7F1D1D",
    "badge_red_text": "#FECACA",
    "success_bg": "#14532D",
    "success_text": "#BBF7D0",
    "error_bg": "#7F1D1D",
    "error_text": "#FECACA",
    "info_bg": "#1E3A8A",
    "info_text": "#BFDBFE",
    "secondary_text": "#E2E8F0",
    "secondary_hover": "#1F2D47",
    "secondary_border": "#2C3E60",
    "secondary_hover_border": "#475569",
    "danger_bg": "#3A1717",
    "danger_text": "#FCA5A5",
    "danger_border": "#7F1D1D",
    "danger_hover_bg": "#4C1D1D",
    "danger_hover_border": "#991B1B",
    "input_disabled": "#17233B",
    "disabled_text": "#64748B",
    "selection_bg": "#1D4ED8",
    "scrollbar": "#334155",
    "scrollbar_hover": "#475569",
    "positive": "#4ADE80",
    "negative": "#F87171",
    "table_header": "#0F1A2E",
    "table_line": "#1B2942",
}

PALETTES = {"light": LIGHT, "dark": DARK}
TOKEN_PATTERN = re.compile(r"\{\{(\w+)\}\}")


def toggle_label(theme: str) -> str:
    """Text for the button that switches to the other theme."""
    return "Light mode" if theme == "dark" else "Dark mode"


def load_stylesheet(theme: str = DEFAULT_THEME, path: str | Path = STYLESHEET_PATH) -> str:
    """Read the CSS template and fill in the colours of the chosen theme."""
    palette = PALETTES.get(theme, LIGHT)
    css = Path(path).read_text(encoding="utf-8")
    for token, value in palette.items():
        css = css.replace("{{" + token + "}}", value)
    return css
