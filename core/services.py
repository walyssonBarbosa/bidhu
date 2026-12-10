"""Catalogue parsing, storage and pair detection."""
import csv
import io
import math
from dataclasses import asdict, dataclass

import numpy as np
from django.conf import settings
from django.db import transaction

from .astro import ARCSEC, find_pairs_arrays
from .cosmology import C_KMS, angular_diameter_distance_kpc, velocity_difference_kms
from .models import Detection, Galaxy, Pair

BATCH = 2000
CRITERIA = ("angular", "size", "physical")

# Header names (lower case, without "_") accepted for each column.
COLUMNS = {
    "obj_id": ("objid", "id"),
    "ra": ("ra",),
    "dec": ("dec",),
    "radius": ("radius", "petroradr", "petrorad", "petror90r", "petror50r"),
    "mag": ("mag", "r", "modelmagr", "petromagr", "cmodelmagr", "g", "modelmagg"),
    "parent_id": ("parentid",),
    "z_spec": ("z", "redshift", "zspec", "specz"),
    "z_spec_err": ("zerr", "zspecerr", "speczerr"),
    "z_phot": ("photoz", "zphot", "photz"),
    "z_phot_err": ("photozerr", "zphoterr", "photzerr"),
    "z_is_spec": ("zisspec",),
}
OPTIONAL = ("radius", "mag", "parent_id", "z", "z_err", "z_is_spec")


def _number(cells, index, low, high):
    """Cell ``index`` as a float inside ``[low, high]``; otherwise None.

    SkyServer writes ``null`` or -9999 where a value is missing.
    """
    if index is None or index >= len(cells):
        return None
    try:
        value = float(cells[index])
    except ValueError:
        return None
    return value if math.isfinite(value) and low <= value <= high else None


def _header_map(cells):
    names = [c.lower().replace("_", "").replace(" ", "") for c in cells]
    found = {}
    for field, aliases in COLUMNS.items():
        for alias in aliases:
            if alias in names:
                found[field] = names.index(alias)
                break
    return found


def parse_catalog(text):
    """Parse a galaxy catalogue from CSV text.

    The first three columns are ``objID, ra, dec`` unless a header names
    them elsewhere. A header may also name optional columns: an angular
    radius (``petroRad_r``), a magnitude, ``parentID``, a spectroscopic
    redshift (``z``, ``zErr``) and a photometric one (``photoz``,
    ``photozErr``). Any line ending, a byte order mark, the ``#Table1``
    line of SkyServer and blank lines are accepted.

    Returns ``(rows, skipped, fields)``: ``rows`` is a list of dicts
    without repeated ids, ``skipped`` counts the data lines left out as
    malformed, out of range or repeated, and ``fields`` lists the optional
    Galaxy fields the file provides.
    """
    rows = {}
    skipped = 0
    cols = {"obj_id": 0, "ra": 1, "dec": 2}
    seen_data = False
    reader = csv.reader(io.StringIO(text.lstrip("﻿"), newline=None))
    for line in reader:
        line = [cell.strip() for cell in line]
        if not any(line) or line[0].startswith("#"):
            continue
        try:
            obj_id = int(line[cols["obj_id"]])
            ra = float(line[cols["ra"]])
            dec = float(line[cols["dec"]])
        except (ValueError, IndexError):
            if seen_data or len(line) < 3:
                skipped += 1
            else:
                # The header before the first data row.
                named = _header_map(line)
                if all(k in named for k in ("obj_id", "ra", "dec")):
                    cols = named
                else:
                    cols = {**named, "obj_id": 0, "ra": 1, "dec": 2}
            continue
        seen_data = True
        valid = (
            math.isfinite(ra)
            and math.isfinite(dec)
            and 0.0 <= ra <= 360.0
            and -90.0 <= dec <= 90.0
            and -(2**63) <= obj_id < 2**63
        )
        if not valid or obj_id in rows:
            skipped += 1
            continue
        row = {"obj_id": obj_id, "ra": ra, "dec": dec}
        if "radius" in cols:
            row["radius"] = _number(line, cols["radius"], 1e-6, 3600.0)
        if "mag" in cols:
            row["mag"] = _number(line, cols["mag"], -5.0, 40.0)
        if "parent_id" in cols:
            parent = _number(line, cols["parent_id"], 1.0, 2.0**63)
            # Read the integer from the text: a float would round 19-digit ids.
            row["parent_id"] = int(line[cols["parent_id"]]) if parent is not None and line[cols["parent_id"]].isdigit() else None
        if "z_spec" in cols or "z_phot" in cols:
            z = _number(line, cols.get("z_spec"), -0.01, 10.0)
            # A BIDHU export marks photometric redshifts with z_is_spec = 0.
            marked_phot = _number(line, cols.get("z_is_spec"), 0.0, 0.0) is not None
            if z is not None and marked_phot:
                row.update(z=z, z_err=_number(line, cols.get("z_spec_err"), 0.0, 5.0), z_is_spec=False)
            elif z is not None:
                row.update(z=z, z_err=_number(line, cols.get("z_spec_err"), 0.0, 5.0), z_is_spec=True)
            else:
                row.update(
                    z=_number(line, cols.get("z_phot"), -0.01, 10.0),
                    z_err=_number(line, cols.get("z_phot_err"), 0.0, 5.0),
                    z_is_spec=False,
                )
        rows[obj_id] = row
    fields = [f for f in ("radius", "mag", "parent_id") if f in cols]
    if "z_spec" in cols or "z_phot" in cols:
        fields += ["z", "z_err", "z_is_spec"]
    return list(rows.values()), skipped, fields


def save_galaxies(rows, fields=()):
    """Store galaxies. Returns the number of new ones.

    Galaxies already in the database keep their position; the optional
    ``fields`` present in this catalogue are updated for them.
    """
    objects = (Galaxy(**row) for row in rows)
    with transaction.atomic():
        before = Galaxy.objects.count()
        if fields:
            Galaxy.objects.bulk_create(
                objects, batch_size=BATCH, update_conflicts=True,
                unique_fields=["obj_id"], update_fields=list(fields),
            )
        else:
            Galaxy.objects.bulk_create(objects, batch_size=BATCH, ignore_conflicts=True)
        return Galaxy.objects.count() - before


@dataclass
class DetectionParams:
    """How a pair is defined. See DETECTION_DEFAULTS in the settings."""

    criterion: str = "angular"
    max_sep_arcsec: float = 60.0
    size_factor: float = 1.0
    rp_max_kpc: float = 50.0
    dv_max_kms: float = 500.0
    max_mag_diff: float | None = None
    drop_same_parent: bool = True

    @classmethod
    def from_dict(cls, data):
        known = {k: v for k, v in (data or {}).items() if k in cls.__dataclass_fields__}
        params = cls(**{**settings.DETECTION_DEFAULTS, **known})
        if params.criterion not in CRITERIA:
            raise ValueError(f"Unknown criterion: {params.criterion}")
        return params

    @classmethod
    def current(cls):
        """Parameters of the latest run, or the defaults."""
        last = Detection.objects.first()
        return cls.from_dict(last.params if last else None)


def _column(values):
    return np.array([np.nan if v is None else v for v in values], dtype=float)


def _redshift_overlap(z1, e1, z2, e2):
    """Overlap of two Gaussian redshift distributions, between 0 and 1.

    Integral of 2 P1 P2 / (P1 + P2), the pair weight of the photometric
    close-pair method of Lopez-Sanjuan et al. (2015): 1 when the two
    distributions coincide, 0 when they do not touch.
    """
    out = np.empty(len(z1))
    u = np.linspace(0.0, 1.0, 257)
    for start in range(0, len(z1), 20000):
        s = slice(start, start + 20000)
        low = np.minimum(z1[s] - 5 * e1[s], z2[s] - 5 * e2[s])[:, None]
        high = np.maximum(z1[s] + 5 * e1[s], z2[s] + 5 * e2[s])[:, None]
        grid = low + (high - low) * u
        p1 = np.exp(-0.5 * ((grid - z1[s, None]) / e1[s, None]) ** 2) / (e1[s, None] * math.sqrt(2 * math.pi))
        p2 = np.exp(-0.5 * ((grid - z2[s, None]) / e2[s, None]) ** 2) / (e2[s, None] * math.sqrt(2 * math.pi))
        total = p1 + p2
        weight = np.divide(2.0 * p1 * p2, total, out=np.zeros_like(total), where=total > 0)
        out[s] = np.trapezoid(weight, grid, axis=1)
    return np.clip(out, 0.0, 1.0)


def _chance_fraction(ra, dec, search, raw_sep, seed=0, repeats=5):
    """Share of the pairs at each separation that chance alone explains.

    The catalogue is scrambled by sliding every galaxy along right
    ascension by a random 20 to 100 search radii. That breaks real pairs
    but keeps the footprint and the large-scale density, so the pairs
    found afterwards are chance alignments (about 1% of the real pairs
    survive the scrambling, a small bias toward caution). Returns a function mapping a
    separation (radians) to ``min(1, scrambled / observed)`` in its bin.
    """
    bins = int(np.clip(math.sqrt(len(raw_sep)) / 2.0, 1, 12))
    # Equal steps in separation: narrow at small separations, where real pairs concentrate.
    edges = np.linspace(0.0, search * (1 + 1e-9), bins + 1)
    observed = np.histogram(raw_sep, edges)[0]
    rng = np.random.default_rng(seed)
    scrambled = np.zeros(bins)
    stretch = np.degrees(search) / np.maximum(np.cos(np.radians(dec)), 0.05)
    # Galaxies pushed past one end of the catalogue come back in at the other,
    # so the scrambled field covers the same range of right ascension.
    start, span = ra.min(), max(ra.max() - ra.min(), 1e-9)
    for _ in range(repeats):
        shift = rng.uniform(20.0, 100.0, len(ra)) * rng.choice((-1.0, 1.0), len(ra)) * stretch
        moved = start + (ra - start + shift) % span
        scrambled += np.histogram(find_pairs_arrays(moved, dec, search)[2], edges)[0]
    fraction = np.minimum(1.0, (scrambled / repeats) / np.maximum(observed, 1))

    def lookup(separation):
        return fraction[np.clip(np.searchsorted(edges, separation, side="right") - 1, 0, bins - 1)]

    return lookup


def detect_pairs(params=None):
    """Search the whole database for pairs and replace the stored ones.

    ``params`` is a :class:`DetectionParams` (default: the latest run's,
    or the settings). Returns the number of pairs stored.

    Criteria
      angular   separation <= max_sep_arcsec.
      size      separation <= size_factor * (radius1 + radius2); a pair
                without both radii falls back to the angular rule.
      physical  both redshifts known, projected separation <= rp_max_kpc
                and redshifts not in disagreement.

    Every pair is also annotated, where the data allow: projected
    separation in kpc, velocity difference, redshift overlap, status and
    the share of pairs at that separation expected by chance.
    """
    params = params or DetectionParams.current()
    cols = list(
        Galaxy.objects.order_by("id").values_list(
            "id", "ra", "dec", "radius", "mag", "parent_id", "z", "z_err", "z_is_spec"
        )
    )
    n = len(cols)
    ids = np.array([c[0] for c in cols], dtype=np.int64)
    ra, dec = _column(c[1] for c in cols), _column(c[2] for c in cols)
    radius, mag = _column(c[3] for c in cols), _column(c[4] for c in cols)
    parent = np.array([c[5] or 0 for c in cols], dtype=np.int64)
    z, z_err = _column(c[6] for c in cols), _column(c[7] for c in cols)
    spec = np.array([bool(c[8]) for c in cols])
    radius = np.where(radius <= settings.MAX_GALAXY_RADIUS_ARCSEC, radius, np.nan)
    z_floor = settings.MIN_DISTANCE_REDSHIFT
    cosmo = settings.COSMOLOGY

    max_sep = params.max_sep_arcsec * ARCSEC
    search = max_sep
    if params.criterion == "size" and np.isfinite(radius).any():
        search = max(max_sep, 2.0 * params.size_factor * np.nanmax(radius) * ARCSEC)
    elif params.criterion == "physical":
        usable = z[np.isfinite(z) & (z >= z_floor)]
        nearest = usable.min() if usable.size else z_floor
        search = min(math.radians(1.0), params.rp_max_kpc / float(angular_diameter_distance_kpc(nearest, **cosmo)))

    i, j, sep = find_pairs_arrays(ra, dec, search) if n > 1 else find_pairs_arrays([], [])
    raw_sep = sep

    # --- redshift information for every candidate -------------------------
    has_z = np.isfinite(z[i]) & np.isfinite(z[j])
    z_mean = (z[i] + z[j]) / 2.0
    far_enough = has_z & (z[i] >= z_floor) & (z[j] >= z_floor)
    rp = np.where(far_enough, sep * angular_diameter_distance_kpc(np.where(far_enough, z_mean, 0.0), **cosmo), np.nan)
    dv = np.where(has_z, velocity_difference_kms(z[i], z[j]), np.nan)
    sigma = np.sqrt(np.nan_to_num(z_err[i]) ** 2 + np.nan_to_num(z_err[j]) ** 2)
    dz = np.abs(z[i] - z[j])
    dz_max = params.dv_max_kms * (1.0 + z_mean) / C_KMS
    disagree = has_z & (dz > dz_max + 3.0 * sigma)
    confirmed = has_z & spec[i] & spec[j] & (dz <= dz_max) & (rp <= params.rp_max_kpc)
    status = np.full(len(i), Pair.UNKNOWN, dtype=object)
    status[has_z] = Pair.COMPATIBLE
    status[disagree] = Pair.NOT_PHYSICAL
    status[confirmed] = Pair.PHYSICAL

    # --- which candidates are pairs ---------------------------------------
    if params.criterion == "angular":
        keep = sep <= max_sep
    elif params.criterion == "size":
        limit = params.size_factor * (radius[i] + radius[j]) * ARCSEC
        keep = np.where(np.isfinite(limit), sep <= limit, sep <= max_sep)
    else:
        keep = far_enough & ~disagree & (rp <= params.rp_max_kpc)
    if params.drop_same_parent:
        keep &= ~((parent[i] != 0) & (parent[i] == parent[j]))
    if params.max_mag_diff is not None:
        diff = np.abs(mag[i] - mag[j])
        keep &= ~(np.isfinite(diff) & (diff > params.max_mag_diff))

    i, j, sep = i[keep], j[keep], sep[keep]
    rp, dv, status = rp[keep], dv[keep], status[keep]

    overlap = np.full(len(i), np.nan)
    with_err = np.isfinite(z[i]) & np.isfinite(z[j]) & (z_err[i] > 0) & (z_err[j] > 0)
    if with_err.any():
        a, b = i[with_err], j[with_err]
        overlap[with_err] = _redshift_overlap(z[a], z_err[a], z[b], z_err[b])

    # Chance alignment is an angular notion; a redshift cut already removes it.
    chance = np.full(len(i), np.nan)
    if params.criterion != "physical" and len(i):
        chance = _chance_fraction(ra, dec, search, raw_sep)(sep)

    def value(x):
        return None if not np.isfinite(x) else float(x)

    pairs = [
        Pair(
            obj_one_id=int(ids[a]), obj_two_id=int(ids[b]), distance=float(s),
            rp_kpc=value(r), dv_kms=value(v), z_overlap=value(o), chance=value(c), status=str(st),
        )
        for a, b, s, r, v, o, c, st in zip(i, j, sep, rp, dv, overlap, chance, status)
    ]
    with transaction.atomic():
        Pair.objects.all().delete()
        Pair.objects.bulk_create(pairs, batch_size=BATCH)
        Detection.objects.create(
            params=asdict(params), galaxies=n, pairs=len(pairs),
            expected_chance=float(np.nansum(chance)) if np.isfinite(chance).any() else None,
        )
    return len(pairs)
