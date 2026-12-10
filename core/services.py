"""Catalogue parsing, storage and pair detection."""
import csv
import io
import math

from django.conf import settings
from django.db import transaction

from .astro import ARCSEC, find_pairs
from .models import Galaxy, Pair

BATCH = 5000


def parse_catalog(text):
    """Parse ``objID,ra,dec`` rows from CSV text.

    Accepts any line ending, a UTF-8 byte order mark, the ``#Table1`` line
    and header that SkyServer writes, blank lines and extra columns.
    Returns ``(rows, skipped)``: ``rows`` is a list of ``(obj_id, ra, dec)``
    without repeated ids, ``skipped`` counts the data lines left out
    because they were malformed, out of range or repeated.
    """
    rows = {}
    skipped = 0
    reader = csv.reader(io.StringIO(text.lstrip("﻿"), newline=None))
    seen_data = False
    for line in reader:
        line = [cell.strip() for cell in line]
        if not any(line) or line[0].startswith("#"):
            continue
        try:
            obj_id = int(line[0])
            ra = float(line[1])
            dec = float(line[2])
        except (ValueError, IndexError):
            if seen_data or len(line) < 3:
                skipped += 1
            # Otherwise it is the header before the first data row.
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
        rows[obj_id] = (obj_id, ra, dec)
    return list(rows.values()), skipped


def save_galaxies(rows):
    """Store new galaxies; ids already in the database are left untouched.

    Returns the number of galaxies added.
    """
    with transaction.atomic():
        before = Galaxy.objects.count()
        Galaxy.objects.bulk_create(
            (Galaxy(obj_id=o, ra=r, dec=d) for o, r, d in rows),
            batch_size=BATCH,
            ignore_conflicts=True,
        )
        return Galaxy.objects.count() - before


def detect_pairs(max_separation_arcsec=None):
    """Search the whole database for close pairs and store the new ones.

    Every galaxy is compared with every other one, whichever import it
    came from. Returns the number of pairs added.
    """
    if max_separation_arcsec is None:
        max_separation_arcsec = settings.PAIR_MAX_SEPARATION_ARCSEC
    data = list(Galaxy.objects.order_by("id").values_list("id", "ra", "dec"))
    if len(data) < 2:
        return 0
    ids = [row[0] for row in data]
    found = find_pairs(
        [row[1] for row in data],
        [row[2] for row in data],
        max_separation_arcsec * ARCSEC,
    )
    with transaction.atomic():
        existing = set(Pair.objects.values_list("obj_one_id", "obj_two_id"))
        new = []
        for i, j, separation in sorted(found):
            # ids are sorted, so i < j already gives obj_one_id < obj_two_id.
            key = (ids[i], ids[j])
            if key not in existing:
                new.append(Pair(obj_one_id=key[0], obj_two_id=key[1], distance=separation))
        Pair.objects.bulk_create(new, batch_size=BATCH)
    return len(new)
