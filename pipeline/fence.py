"""Geometry of the dumpsite fence (data/site.json). Numpy only, so it also works offline."""
from __future__ import annotations

import math

import numpy as np

from .config import FENCE, SITE

# metres per degree at the site's latitude
_F = math.radians(SITE["lat"])
KY = 111132.95 - 559.85 * math.cos(2 * _F) + 1.175 * math.cos(4 * _F)
KX = 111412.88 * math.cos(_F) - 93.5 * math.cos(3 * _F)


def edge_distance_m(lat: float, lon: float) -> float:
    """Metres from a point to the fence; 0 inside it."""
    x, y = (lon - SITE["lon"]) * KX, (lat - SITE["lat"]) * KY
    p = [((b - SITE["lon"]) * KX, (a - SITE["lat"]) * KY) for a, b in FENCE]
    best, inside = float("inf"), False
    for (ax, ay), (bx, by) in zip(p, p[1:] + p[:1]):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / ((dx * dx + dy * dy) or 1e-9)))
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
        if (ay > y) != (by > y) and x < dx * (y - ay) / dy + ax:
            inside = not inside
    return 0.0 if inside else best


def outline(crs) -> list[tuple[float, float]]:
    """Fence corners in a projected coordinate system."""
    from pyproj import Transformer
    t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    return [t.transform(lon, lat) for lat, lon in FENCE]


def mask(left: float, top: float, res: float, shape: tuple[int, int], crs) -> np.ndarray:
    """True for pixels whose centre is inside the fence."""
    yy, xx = np.mgrid[:shape[0], :shape[1]]
    x, y = left + (xx + .5) * res, top - (yy + .5) * res
    out = np.zeros(shape, bool)
    p = outline(crs)
    for (ax, ay), (bx, by) in zip(p, p[1:] + p[:1]):
        if ay != by:
            out ^= ((ay > y) != (by > y)) & (x < (bx - ax) * (y - ay) / (by - ay) + ax)
    return out
