"""Helpers for the N16 display: read the framebuffer and draw it as text."""

from .isa import DISPLAY_BASE, DISPLAY_W, DISPLAY_H, DISPLAY_WORDS

# Colour index (word & 0xF) -> hex colour used by the window front end.
PALETTE = ["#000000", "#ffffff", "#e53935", "#43a047", "#1e88e5", "#fdd835",
           "#00acc1", "#d81b60", "#757575", "#fb8c00", "#8e24aa", "#6d4c41",
           "#a5d6a7", "#90caf9", "#ffe082", "#bdbdbd"]

ASCII_CHARS = ".#RGBYCM+"          # colours 0-8; anything higher prints as '*'


def framebuffer(sim):
    """The display as a flat list of colour indices (row-major, 48x48)."""
    return [w & 0xF for w in sim.mem[DISPLAY_BASE:DISPLAY_BASE + DISPLAY_WORDS]]


def pixel(sim, x, y):
    return sim.mem[DISPLAY_BASE + y * DISPLAY_W + x] & 0xF


def ascii_frame(sim):
    fb = framebuffer(sim)
    rows = []
    for y in range(DISPLAY_H):
        row = fb[y * DISPLAY_W:(y + 1) * DISPLAY_W]
        rows.append("".join(ASCII_CHARS[c] if c < len(ASCII_CHARS) else "*" for c in row))
    return "\n".join(rows)
