"""Shared colours (kept in sync with web/src/theme/tokens.css)."""

PRIMARY = "#2F80FF"
VIOLET = "#8B5CF6"
CORAL = "#FF5A4E"
GREEN = "#22C08A"
AMBER = "#F5A524"
MUTED = "#9A9CB0"
INK = "#1D1F2C"

CONTEXT_COLORS = [
    "#2F80FF", "#FF5A4E", "#22C08A", "#8B5CF6", "#F5A524", "#14B8C4", "#EC4899", "#6366F1",
    "#84CC16", "#F97316", "#0EA5E9", "#A855F7", "#10B981", "#E11D48", "#EAB308", "#64748B",
]  # fmt: skip
KERNEL_COLOR = "#7C8197"


def context_color(index: int, kind: str = "") -> str:
    if kind == "kernel":
        return KERNEL_COLOR
    return CONTEXT_COLORS[index % len(CONTEXT_COLORS)]
