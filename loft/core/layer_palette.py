LAYER_COLOR_PALETTE = (
    ("blue", "#2f6db2", (0.18, 0.43, 0.70)),
    ("green", "#2e8b57", (0.18, 0.55, 0.34)),
    ("orange", "#d97706", (0.85, 0.47, 0.02)),
    ("magenta", "#c2418c", (0.76, 0.25, 0.55)),
    ("teal", "#0f766e", (0.06, 0.46, 0.43)),
    ("gold", "#a16207", (0.63, 0.38, 0.03)),
)


def _palette_entry_for_altitude(altitude):
    scaled_altitude = int(round(float(altitude or 0.0) * 10.0))
    return LAYER_COLOR_PALETTE[abs(scaled_altitude) % len(LAYER_COLOR_PALETTE)]


def layer_color_name(altitude):
    return _palette_entry_for_altitude(altitude)[0]


def layer_color_matplotlib(altitude):
    return _palette_entry_for_altitude(altitude)[1]


def layer_color_rgba(altitude, alpha=1.0):
    r, g, b = _palette_entry_for_altitude(altitude)[2]
    return (r, g, b, alpha)
