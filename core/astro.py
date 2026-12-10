"""Angular separation and close-pair search on the celestial sphere."""
import math

import numpy as np
from scipy.spatial import cKDTree

ARCSEC = math.radians(1.0 / 3600.0)
ARCMIN = math.radians(1.0 / 60.0)


def angular_separation(ra1, dec1, ra2, dec2):
    """Separation in radians between two positions given in degrees.

    Uses the haversine form of the spherical law of cosines. It gives the
    same angle as ``acos(sin d1 sin d2 + cos d1 cos d2 cos(ra2 - ra1))`` but
    stays accurate for very small separations and never leaves the domain
    of the inverse function because of rounding.
    """
    ra1, dec1, ra2, dec2 = map(math.radians, (ra1, dec1, ra2, dec2))
    h = (
        math.sin((dec2 - dec1) / 2.0) ** 2
        + math.cos(dec1) * math.cos(dec2) * math.sin((ra2 - ra1) / 2.0) ** 2
    )
    return 2.0 * math.asin(min(1.0, math.sqrt(h)))


def find_pairs_arrays(ra, dec, max_separation=ARCMIN):
    """Find every pair of positions closer than ``max_separation`` (radians).

    ``ra`` and ``dec`` are sequences in degrees. Returns three arrays
    ``(i, j, separation)`` with ``i < j``, ordered by ``i`` then ``j``, and
    the separation in radians.

    Positions become unit vectors and a k-d tree is searched by chord
    length, so the cost grows as n log n instead of the n**2 of comparing
    every combination.
    """
    empty = (np.empty(0, dtype=np.intp), np.empty(0, dtype=np.intp), np.empty(0))
    ra = np.radians(np.asarray(ra, dtype=float))
    dec = np.radians(np.asarray(dec, dtype=float))
    if ra.size < 2:
        return empty
    cos_dec = np.cos(dec)
    xyz = np.column_stack((cos_dec * np.cos(ra), cos_dec * np.sin(ra), np.sin(dec)))
    chord = 2.0 * math.sin(min(max_separation, math.pi) / 2.0)
    # Search slightly wide, then apply the exact threshold below.
    candidates = cKDTree(xyz).query_pairs(chord * (1.0 + 1e-9) + 1e-15, output_type="ndarray")
    if len(candidates) == 0:
        return empty
    i, j = candidates[:, 0], candidates[:, 1]
    # Haversine on the candidates: exact even where the chord loses digits.
    h = (
        np.sin((dec[j] - dec[i]) / 2.0) ** 2
        + cos_dec[i] * cos_dec[j] * np.sin((ra[j] - ra[i]) / 2.0) ** 2
    )
    separation = 2.0 * np.arcsin(np.minimum(1.0, np.sqrt(h)))
    keep = separation <= max_separation
    i, j, separation = i[keep], j[keep], separation[keep]
    order = np.lexsort((j, i))
    return i[order], j[order], separation[order]


def find_pairs(ra, dec, max_separation=ARCMIN):
    """Same as :func:`find_pairs_arrays`, as a list of ``(i, j, separation)``."""
    i, j, separation = find_pairs_arrays(ra, dec, max_separation)
    return [(int(a), int(b), float(s)) for a, b, s in zip(i, j, separation)]
