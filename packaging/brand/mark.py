"""The Chief of Staff mark: one geometry, used for every icon size and the SVG.

Three equal arc segments on one orbit (sealed roles), an opening at the upper right, a centre dot.
Coordinates are on a 100 x 100 grid; y grows downward.
"""
import math

CX = CY = 50.0
RADIUS = 27.0            # orbit radius (centre of the stroke)
STROKE = 10.5            # arc stroke width
DOT = 7.6                # centre dot radius
OPENING_AT = -28.0       # direction of the opening, degrees (0 = right, -90 = up)
OPENING = 100.0          # angle between the two arc ends that face the opening (centre to centre)
GAP_CLEAR = 5.0          # visible space between neighbouring caps, in grid units


def segments() -> list[tuple[float, float]]:
    """(start, end) angles in degrees, clockwise, for the three arcs."""
    cap = math.degrees(STROKE / 2 / RADIUS)                  # angle eaten by one round cap
    gap = 2 * cap + math.degrees(GAP_CLEAR / RADIUS)          # centre-to-centre gap between arcs
    span = (360.0 - OPENING - 2 * gap) / 3
    start = OPENING_AT + OPENING / 2
    out = []
    for _ in range(3):
        out.append((start, start + span))
        start += span + gap
    return out


def svg(ink: str = "#15151b", arc: str = "#f4f4f6", dot: str = "#7c7cf0", tile: bool = True, size: int = 100) -> str:
    parts = []
    if tile:
        parts.append(f'<rect x="0" y="0" width="100" height="100" rx="23" fill="{ink}"/>')
    for a, b in segments():
        x1, y1 = CX + RADIUS * math.cos(math.radians(a)), CY + RADIUS * math.sin(math.radians(a))
        x2, y2 = CX + RADIUS * math.cos(math.radians(b)), CY + RADIUS * math.sin(math.radians(b))
        large = 1 if b - a > 180 else 0
        parts.append(f'<path d="M{x1:.3f} {y1:.3f}A{RADIUS} {RADIUS} 0 {large} 1 {x2:.3f} {y2:.3f}" '
                     f'fill="none" stroke="{arc}" stroke-width="{STROKE}" stroke-linecap="round"/>')
    parts.append(f'<circle cx="{CX}" cy="{CY}" r="{DOT}" fill="{dot}"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="{size}" height="{size}">'
            + "".join(parts) + "</svg>")


def arc_distance(x: float, y: float) -> float:
    """Signed distance (grid units) from a point to the nearest arc segment; < 0 inside the stroke."""
    dx, dy = x - CX, y - CY
    ang = math.degrees(math.atan2(dy, dx))
    best = 1e9
    for a, b in segments():
        rel = (ang - a) % 360
        if rel <= b - a:
            d = abs(math.hypot(dx, dy) - RADIUS) - STROKE / 2
        else:
            d = min(math.hypot(x - (CX + RADIUS * math.cos(math.radians(t))), y - (CY + RADIUS * math.sin(math.radians(t))))
                    for t in (a, b)) - STROKE / 2
        best = min(best, d)
    return best


def dot_distance(x: float, y: float) -> float:
    return math.hypot(x - CX, y - CY) - DOT
