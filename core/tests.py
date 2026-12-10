import itertools
import math
import random
from pathlib import Path

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core import mail
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from .astro import ARCMIN, ARCSEC, angular_separation, find_pairs
from .models import Galaxy, Pair
from .services import detect_pairs, parse_catalog, save_galaxies

SAMPLE = Path(settings.BASE_DIR) / "data" / "sample_100_galaxies.csv"


def law_of_cosines(ra1, dec1, ra2, dec2):
    """The formula of the monograph (Quadro 5), for comparison."""
    d1, d2 = math.radians(dec1), math.radians(dec2)
    return math.acos(
        math.sin(d1) * math.sin(d2)
        + math.cos(d1) * math.cos(d2) * math.cos(math.radians(ra2) - math.radians(ra1))
    )


class SeparationTests(SimpleTestCase):
    def test_same_position_is_zero_everywhere(self):
        rng = random.Random(1)
        for _ in range(20000):
            ra, dec = rng.uniform(0, 360), rng.uniform(-90, 90)
            self.assertEqual(angular_separation(ra, dec, ra, dec), 0.0)

    def test_agrees_with_law_of_cosines_at_arcminute_scale(self):
        a = angular_separation(165.97630, 40.85003, 165.96974, 40.84902)
        self.assertAlmostEqual(a, law_of_cosines(165.97630, 40.85003, 165.96974, 40.84902), delta=1e-12)

    def test_small_separations_keep_precision(self):
        for arcsec in (1.0, 0.01, 0.0001):
            sep = angular_separation(120.0, 30.0, 120.0, 30.0 + arcsec / 3600.0)
            self.assertAlmostEqual(sep / (arcsec * ARCSEC), 1.0, places=6)

    def test_right_ascension_wraps_at_zero(self):
        sep = angular_separation(359.999, 0.0, 0.001, 0.0)
        self.assertAlmostEqual(math.degrees(sep), 0.002, places=9)

    def test_poles(self):
        self.assertAlmostEqual(angular_separation(10, 90, 200, -90), math.pi, places=12)


class FindPairsTests(SimpleTestCase):
    def brute_force(self, ra, dec, limit):
        return {
            (i, j)
            for i, j in itertools.combinations(range(len(ra)), 2)
            if angular_separation(ra[i], dec[i], ra[j], dec[j]) <= limit
        }

    def test_matches_brute_force(self):
        rng = random.Random(7)
        ra = [rng.uniform(0, 3) for _ in range(600)]
        dec = [rng.uniform(-1, 1) for _ in range(600)]
        # around the 0/360 boundary and close to a pole
        ra += [rng.choice((359.99, 0.0)) + rng.uniform(0, 0.01) for _ in range(100)]
        dec += [rng.uniform(-0.01, 0.01) for _ in range(100)]
        ra += [rng.uniform(0, 360) for _ in range(100)]
        dec += [rng.uniform(89.98, 90) for _ in range(100)]
        found = find_pairs(ra, dec, ARCMIN)
        expected = self.brute_force(ra, dec, ARCMIN)
        self.assertGreater(len(expected), 50)
        self.assertEqual({(i, j) for i, j, _ in found}, expected)
        for i, j, sep in found:
            self.assertAlmostEqual(sep, angular_separation(ra[i], dec[i], ra[j], dec[j]), delta=1e-13)

    def test_identical_positions_are_a_pair(self):
        self.assertEqual(find_pairs([10.0, 10.0], [5.0, 5.0]), [(0, 1, 0.0)])

    def test_empty_and_single(self):
        self.assertEqual(find_pairs([], []), [])
        self.assertEqual(find_pairs([1.0], [1.0]), [])


class ParseCatalogTests(SimpleTestCase):
    def test_line_endings_header_and_comment(self):
        for newline in ("\n", "\r\n", "\r"):
            text = newline.join(["#Table1", "objID,ra,dec", "1,10.5,-3.25", "2,11.5,4", ""])
            rows, skipped = parse_catalog(text)
            self.assertEqual(rows, [(1, 10.5, -3.25), (2, 11.5, 4.0)])
            self.assertEqual(skipped, 0)

    def test_bom_spaces_and_extra_columns(self):
        rows, skipped = parse_catalog("﻿ 1237648720142401611 , 165.97 , 40.85 , 17.2\n")
        self.assertEqual(rows, [(1237648720142401611, 165.97, 40.85)])
        self.assertEqual(skipped, 0)

    def test_bad_lines_are_counted_not_fatal(self):
        text = "1,10,10\n2,abc,10\n3,10\n4,400,0\n5,10,95\n1,10,10\n6,nan,0\n7,20,20\n"
        rows, skipped = parse_catalog(text)
        self.assertEqual([r[0] for r in rows], [1, 7])
        self.assertEqual(skipped, 6)

    def test_large_file_loses_no_line(self):
        # The old reader split uploads in 64 KiB blocks and broke the lines
        # at each boundary.
        lines = [f"{i},{(i * 0.001) % 360:.5f},{(i % 170) - 85:.5f}" for i in range(1, 20001)]
        text = "objID,ra,dec\r\n" + "\r\n".join(lines)
        self.assertGreater(len(text), 5 * 64 * 1024)
        rows, skipped = parse_catalog(text)
        self.assertEqual((len(rows), skipped), (20000, 0))


class DetectionTests(TestCase):
    def test_monograph_sample_gives_17_pairs(self):
        rows, skipped = parse_catalog(SAMPLE.read_text())
        self.assertEqual((len(rows), skipped), (100, 0))
        self.assertEqual(save_galaxies(rows), 100)
        self.assertEqual(detect_pairs(), 17)
        pairs = {(p.obj_one.obj_id, p.obj_two.obj_id) for p in Pair.objects.select_related("obj_one", "obj_two")}
        self.assertIn((6, 7), pairs)
        self.assertIn((48, 52), pairs)
        self.assertEqual(len(pairs), 17)
        # Table 6 of the monograph, first row
        first = Pair.objects.get(obj_one__obj_id=6, obj_two__obj_id=7)
        self.assertAlmostEqual(first.distance, 8.838216495320044e-05, delta=1e-12)
        # running again adds nothing
        self.assertEqual(detect_pairs(), 0)
        self.assertEqual(Pair.objects.count(), 17)

    def test_pairs_are_found_across_imports(self):
        save_galaxies([(1, 100.0, 10.0)])
        self.assertEqual(detect_pairs(), 0)
        save_galaxies([(2, 100.005, 10.0)])
        self.assertEqual(detect_pairs(), 1)

    def test_reimport_does_not_duplicate(self):
        self.assertEqual(save_galaxies([(1, 1.0, 1.0), (2, 2.0, 2.0)]), 2)
        self.assertEqual(save_galaxies([(2, 2.0, 2.0), (3, 3.0, 3.0)]), 1)
        self.assertEqual(Galaxy.objects.count(), 3)

    def test_threshold_is_configurable(self):
        save_galaxies([(1, 100.0, 10.0), (2, 100.0, 10.05)])  # 3 arcmin apart
        self.assertEqual(detect_pairs(), 0)
        self.assertEqual(detect_pairs(max_separation_arcsec=200), 1)


class ViewTests(TestCase):
    def upload(self, content, option="impchec", name="g.csv"):
        return self.client.post(
            reverse("import_data"),
            {"source": "csv", "options": option, "file": SimpleUploadedFile(name, content)},
        )

    def test_pages_render_when_empty(self):
        for name, args in [
            ("home", []), ("about", []), ("contact", []), ("display_chart", []),
            ("import_data", []), ("check", []), ("view", ["galaxies"]), ("view", ["pairs"]),
        ]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)

    def test_import_and_check_flow(self):
        response = self.upload(SAMPLE.read_bytes())
        self.assertContains(response, "100 galaxies")
        self.assertContains(response, "17 new pairs")
        self.assertEqual(Pair.objects.count(), 17)
        for name, args in [("view", ["galaxies"]), ("view", ["pairs"]), ("display_chart", []), ("check", [])]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)
        pair = Pair.objects.first()
        self.assertContains(self.client.get(reverse("display_pair", args=[pair.pk])), "arcsec")
        self.assertEqual(self.client.get(reverse("display_galaxy", args=[6])).status_code, 200)
        self.assertEqual(self.client.get(reverse("display_galaxy", args=[999])).status_code, 404)

    def test_second_import_is_compared_with_first(self):
        self.upload(b"objID,ra,dec\n1,100.0,10.0\n")
        response = self.upload(b"2,100.005,10.0\n")
        self.assertContains(response, "1 new pair")

    def test_import_only_then_check_needs_post(self):
        self.upload(SAMPLE.read_bytes(), option="imponly")
        self.assertEqual(Pair.objects.count(), 0)
        self.client.get(reverse("check"))
        self.assertEqual(Pair.objects.count(), 0)
        self.assertContains(self.client.post(reverse("check")), "17 pairs")
        self.assertContains(self.client.post(reverse("check")), "could not identify new pairs")

    def test_garbage_upload_shows_error(self):
        response = self.upload(b"this is not a catalogue\n")
        self.assertContains(response, "No valid")
        self.assertEqual(Galaxy.objects.count(), 0)

    def test_missing_file_shows_error(self):
        response = self.client.post(reverse("import_data"), {"source": "csv", "options": "imponly"})
        self.assertContains(response, "Choose a CSV file")

    def test_pagination(self):
        save_galaxies([(i, i * 0.5, 0.0) for i in range(1, 251)])
        first = self.client.get(reverse("view", args=["galaxies"]))
        self.assertContains(first, "Page 1 of 3")
        self.assertNotContains(first, "fa-arrow-left")
        last = self.client.get(reverse("view", args=["galaxies"]), {"page": 3})
        self.assertNotContains(last, "fa-arrow-right")
        self.assertEqual(len(last.context["page"]), 50)
        self.assertEqual(self.client.get(reverse("view", args=["galaxies"]), {"page": "x"}).status_code, 200)
        self.assertEqual(self.client.get(reverse("view", args=["other"])).status_code, 404)

    def test_downloads(self):
        self.upload(SAMPLE.read_bytes())
        galaxies = b"".join(self.client.get(reverse("download", args=["galaxies"])).streaming_content).decode()
        self.assertEqual(len(galaxies.splitlines()), 101)
        rows, skipped = parse_catalog(galaxies)  # the export can be imported back
        self.assertEqual((len(rows), skipped), (100, 0))
        pairs = b"".join(self.client.get(reverse("download", args=["pairs"])).streaming_content).decode()
        self.assertEqual(len(pairs.splitlines()), 18)
        self.assertEqual(self.client.get(reverse("download", args=["x"])).status_code, 404)

    def test_contact_without_recipient_reports_error(self):
        with override_settings(CONTACT_EMAIL=""):
            response = self.client.post(
                reverse("contact"),
                {"contact_name": "Ana", "contact_email": "ana@example.com", "content": "Oi"},
            )
        self.assertContains(response, "Something went wrong")

    @override_settings(CONTACT_EMAIL="bidhu@example.com")
    def test_contact_sends_mail(self):
        response = self.client.post(
            reverse("contact"),
            {"contact_name": "Ana", "contact_email": "ana@example.com", "content": "Olá <b>&"},
        )
        self.assertContains(response, "successfully sent")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Olá <b>&", mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].reply_to, ["ana@example.com"])
