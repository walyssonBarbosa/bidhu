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
from .cosmology import angular_diameter_distance_kpc, velocity_difference_kms
from .models import Detection
from .services import DetectionParams, detect_pairs, parse_catalog, save_galaxies

SAMPLE = Path(settings.BASE_DIR) / "data" / "sample_100_galaxies.csv"
CHECK = {
    "criterion": "angular", "max_sep_arcsec": 60, "size_factor": 1, "rp_max_kpc": 50,
    "dv_max_kms": 500, "max_mag_diff": "", "drop_same_parent": "on",
}


def G(obj_id, ra, dec, **extra):
    return {"obj_id": obj_id, "ra": ra, "dec": dec, **extra}


def P(**changes):
    return DetectionParams.from_dict(changes)


def offset(arcsec):
    return arcsec / 3600.0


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
            rows, skipped, fields = parse_catalog(text)
            self.assertEqual(rows, [G(1, 10.5, -3.25), G(2, 11.5, 4.0)])
            self.assertEqual((skipped, fields), (0, []))

    def test_bom_spaces_and_extra_columns(self):
        rows, skipped, _ = parse_catalog(chr(0xFEFF) + " 1237648720142401611 , 165.97 , 40.85 , 17.2\n")
        self.assertEqual(rows, [G(1237648720142401611, 165.97, 40.85)])
        self.assertEqual(skipped, 0)

    def test_bad_lines_are_counted_not_fatal(self):
        text = "1,10,10\n2,abc,10\n3,10\n4,400,0\n5,10,95\n1,10,10\n6,nan,0\n7,20,20\n"
        rows, skipped, _ = parse_catalog(text)
        self.assertEqual([r["obj_id"] for r in rows], [1, 7])
        self.assertEqual(skipped, 6)

    def test_large_file_loses_no_line(self):
        # The old reader split uploads in 64 KiB blocks and broke the lines
        # at each boundary.
        lines = [f"{i},{(i * 0.001) % 360:.5f},{(i % 170) - 85:.5f}" for i in range(1, 20001)]
        text = "objID,ra,dec\r\n" + "\r\n".join(lines)
        self.assertGreater(len(text), 5 * 64 * 1024)
        rows, skipped, _ = parse_catalog(text)
        self.assertEqual((len(rows), skipped), (20000, 0))

    def test_optional_columns_by_header_name(self):
        text = (
            "#Table1\n"
            "dec,photozErr,objID,z,ra,petroRad_r,parentID,photoz,zErr,r\n"
            "10.0,0.03,1237648720142401611,0.0512,150.0,4.5,1237648720142401600,0.06,0.0001,16.2\n"
            "10.1,0.04,2,null,150.1,-9999,0,0.07,-9999,17.0\n"
            "10.2,-9999,3,,150.2,,,-9999,,\n"
        )
        rows, skipped, fields = parse_catalog(text)
        self.assertEqual(skipped, 0)
        self.assertEqual(fields, ["radius", "mag", "parent_id", "z", "z_err", "z_is_spec"])
        self.assertEqual(rows[0], {
            "obj_id": 1237648720142401611, "ra": 150.0, "dec": 10.0, "radius": 4.5, "mag": 16.2,
            "parent_id": 1237648720142401600, "z": 0.0512, "z_err": 0.0001, "z_is_spec": True,
        })
        # no spectrum: the photometric redshift is used; missing values become None
        self.assertEqual(rows[1], {
            "obj_id": 2, "ra": 150.1, "dec": 10.1, "radius": None, "mag": 17.0,
            "parent_id": None, "z": 0.07, "z_err": 0.04, "z_is_spec": False,
        })
        self.assertEqual((rows[2]["z"], rows[2]["radius"], rows[2]["mag"]), (None, None, None))


class DetectionTests(TestCase):
    def test_monograph_sample_gives_17_pairs(self):
        rows, skipped, fields = parse_catalog(SAMPLE.read_text())
        self.assertEqual((len(rows), skipped, fields), (100, 0, []))
        self.assertEqual(save_galaxies(rows), 100)
        self.assertEqual(detect_pairs(), 17)
        pairs = {(p.obj_one.obj_id, p.obj_two.obj_id) for p in Pair.objects.select_related("obj_one", "obj_two")}
        self.assertIn((6, 7), pairs)
        self.assertIn((48, 52), pairs)
        self.assertEqual(len(pairs), 17)
        # Table 6 of the monograph, first row
        first = Pair.objects.get(obj_one__obj_id=6, obj_two__obj_id=7)
        self.assertAlmostEqual(first.distance, 8.838216495320044e-05, delta=1e-12)
        self.assertEqual(first.status, Pair.UNKNOWN)
        # a sparse hand-picked sample: chance explains almost none of it
        self.assertLess(Detection.objects.first().expected_chance, 1.0)
        # running again gives the same table
        self.assertEqual(detect_pairs(), 17)
        self.assertEqual(Pair.objects.count(), 17)

    def test_pairs_are_found_across_imports(self):
        save_galaxies([G(1, 100.0, 10.0)])
        self.assertEqual(detect_pairs(), 0)
        save_galaxies([G(2, 100.005, 10.0)])
        self.assertEqual(detect_pairs(), 1)

    def test_reimport_does_not_duplicate(self):
        self.assertEqual(save_galaxies([G(1, 1.0, 1.0), G(2, 2.0, 2.0)]), 2)
        self.assertEqual(save_galaxies([G(2, 2.0, 2.0), G(3, 3.0, 3.0)]), 1)
        self.assertEqual(Galaxy.objects.count(), 3)

    def test_reimport_fills_optional_columns_only(self):
        save_galaxies([G(1, 1.0, 1.0, radius=None), G(2, 2.0, 2.0, radius=3.0)], ["radius"])
        added = save_galaxies([G(1, 9.0, 9.0, z=0.05, z_err=None, z_is_spec=True)], ["z", "z_err", "z_is_spec"])
        self.assertEqual(added, 0)
        one, two = Galaxy.objects.get(obj_id=1), Galaxy.objects.get(obj_id=2)
        self.assertEqual((one.ra, one.z, one.z_is_spec), (1.0, 0.05, True))
        self.assertEqual((two.radius, two.z), (3.0, None))

    def test_threshold_is_configurable(self):
        save_galaxies([G(1, 100.0, 10.0), G(2, 100.0, 10.05)])  # 3 arcmin apart
        self.assertEqual(detect_pairs(), 0)
        self.assertEqual(detect_pairs(P(max_sep_arcsec=200)), 1)
        # the next run without arguments keeps the last criterion
        self.assertEqual(detect_pairs(), 1)


class CosmologyTests(SimpleTestCase):
    def test_angular_scale_matches_reference_values(self):
        # H0 = 70, Om = 0.3, flat: 1.844 kpc/arcsec at z = 0.1 and 8.008 at z = 1
        self.assertAlmostEqual(float(angular_diameter_distance_kpc(0.1)) * ARCSEC, 1.844, places=2)
        self.assertAlmostEqual(float(angular_diameter_distance_kpc(1.0)) * ARCSEC, 8.008, places=2)
        self.assertEqual(float(angular_diameter_distance_kpc(0.0)), 0.0)

    def test_velocity_difference(self):
        self.assertAlmostEqual(float(velocity_difference_kms(0.1, 0.1)), 0.0)
        self.assertAlmostEqual(float(velocity_difference_kms(0.101, 0.100)), 299792.458 * 0.001 / 1.1005, places=3)


class CriteriaTests(TestCase):
    Z = ["z", "z_err", "z_is_spec"]

    def pair(self):
        return Pair.objects.get()

    def ids(self):
        return {(p.obj_one.obj_id, p.obj_two.obj_id) for p in Pair.objects.select_related("obj_one", "obj_two")}

    def spec(self, obj_id, ra, dec, z):
        return G(obj_id, ra, dec, z=z, z_err=None, z_is_spec=True)

    def phot(self, obj_id, ra, dec, z, err=0.03):
        return G(obj_id, ra, dec, z=z, z_err=err, z_is_spec=False)

    def test_size_criterion_scales_with_radius(self):
        save_galaxies([
            G(1, 100.0, 0.0, radius=35.0), G(2, 100.0, offset(65), radius=35.0),   # big, 65" apart
            G(3, 200.0, 0.0, radius=5.0), G(4, 200.0, offset(30), radius=5.0),     # small, 30" apart
        ], ["radius"])
        detect_pairs(P())
        self.assertEqual(self.ids(), {(3, 4)})
        detect_pairs(P(criterion="size"))
        self.assertEqual(self.ids(), {(1, 2)})
        self.assertEqual(detect_pairs(P(criterion="size", size_factor=3.5)), 2)

    def test_size_criterion_falls_back_without_radius(self):
        save_galaxies([G(1, 100.0, 0.0, radius=2.0), G(2, 100.0, offset(30), radius=None)], ["radius"])
        self.assertEqual(detect_pairs(P(criterion="size")), 1)
        self.assertEqual(detect_pairs(P(criterion="size", max_sep_arcsec=20)), 0)

    def test_absurd_radius_is_ignored(self):
        save_galaxies([G(1, 100.0, 0.0, radius=3000.0), G(2, 100.0, 0.2, radius=3000.0)], ["radius"])
        self.assertEqual(detect_pairs(P(criterion="size")), 0)

    def test_spectroscopic_pair_is_physical(self):
        save_galaxies([self.spec(1, 100.0, 0.0, 0.1000), self.spec(2, 100.0, offset(20), 0.1005)], self.Z)
        self.assertEqual(detect_pairs(P()), 1)
        pair = self.pair()
        self.assertEqual(pair.status, Pair.PHYSICAL)
        self.assertAlmostEqual(pair.z_overlap, 0.96, delta=0.02)     # 136 km/s inside a 500 km/s window
        self.assertAlmostEqual(pair.rp_kpc, 20 * 1.845, delta=0.3)
        self.assertAlmostEqual(pair.dv_kms, 136.2, delta=0.5)
        self.assertEqual(detect_pairs(P(criterion="physical")), 1)
        self.assertIsNone(self.pair().chance)
        self.assertEqual(detect_pairs(P(criterion="physical", rp_max_kpc=30)), 0)

    def test_projection_is_labelled_and_left_out_of_physical(self):
        save_galaxies([self.spec(1, 100.0, 0.0, 0.10), self.spec(2, 100.0, offset(20), 0.11)], self.Z)
        self.assertEqual(detect_pairs(P()), 1)
        self.assertEqual(self.pair().status, Pair.NOT_PHYSICAL)
        self.assertEqual(detect_pairs(P(criterion="physical")), 0)

    def test_physical_reaches_beyond_one_arcminute_for_nearby_galaxies(self):
        # 4 arcmin apart at z = 0.006 is about 30 kpc: missed by the fixed 1 arcmin limit
        save_galaxies([self.spec(1, 100.0, 0.0, 0.0060), self.spec(2, 100.0, offset(240), 0.0061)], self.Z)
        self.assertEqual(detect_pairs(P()), 0)
        self.assertEqual(detect_pairs(P(criterion="physical")), 1)
        self.assertAlmostEqual(self.pair().rp_kpc, 30.0, delta=1.5)

    def test_redshift_below_floor_gives_no_distance(self):
        save_galaxies([self.spec(1, 100.0, 0.0, 0.0010), self.spec(2, 100.0, offset(20), 0.0011)], self.Z)
        self.assertEqual(detect_pairs(P()), 1)
        self.assertIsNone(self.pair().rp_kpc)
        self.assertEqual(self.pair().status, Pair.COMPATIBLE)
        self.assertEqual(detect_pairs(P(criterion="physical")), 0)

    def test_photometric_redshifts(self):
        save_galaxies([
            self.phot(1, 100.0, 0.0, 0.20), self.phot(2, 100.0, offset(10), 0.20),   # same distribution
            self.phot(3, 200.0, 0.0, 0.20), self.phot(4, 200.0, offset(10), 0.50),   # 7 sigma apart
            self.phot(5, 300.0, 0.0, 0.20), self.phot(6, 300.0, offset(10), 0.23),   # partial overlap
        ], self.Z)
        self.assertEqual(detect_pairs(P()), 3)
        same, apart, partial = Pair.objects.order_by("id")
        self.assertEqual((same.status, apart.status, partial.status),
                         (Pair.COMPATIBLE, Pair.NOT_PHYSICAL, Pair.COMPATIBLE))
        self.assertAlmostEqual(same.z_overlap, 1.0, places=6)
        self.assertLess(apart.z_overlap, 1e-4)
        self.assertTrue(0.5 < partial.z_overlap < 0.95)
        # the physical criterion keeps what the redshifts do not rule out
        self.assertEqual(detect_pairs(P(criterion="physical")), 2)

    def test_agreement_between_a_spectrum_and_a_photometric_redshift(self):
        save_galaxies([
            self.spec(1, 100.0, 0.0, 0.0945), self.phot(2, 100.0, offset(10), 0.0942, 0.02),
            self.spec(3, 200.0, 0.0, 0.0945), self.phot(4, 200.0, offset(10), 0.1545, 0.02),
        ], self.Z)
        detect_pairs(P())
        near, far = Pair.objects.order_by("id")
        self.assertGreater(near.z_overlap, 0.99)
        self.assertLess(far.z_overlap, 0.02)
        self.assertEqual((near.status, far.status), (Pair.COMPATIBLE, Pair.COMPATIBLE))  # 3 sigma: not ruled out

    def test_no_redshift_is_unknown_and_not_physical(self):
        save_galaxies([G(1, 100.0, 0.0), G(2, 100.0, offset(10))])
        self.assertEqual(detect_pairs(P()), 1)
        self.assertEqual(self.pair().status, Pair.UNKNOWN)
        self.assertEqual(detect_pairs(P(criterion="physical")), 0)

    def test_same_parent_and_magnitude_filters(self):
        save_galaxies([
            G(1, 100.0, 0.0, parent_id=77, mag=15.0), G(2, 100.0, offset(10), parent_id=77, mag=15.5),
            G(3, 200.0, 0.0, parent_id=None, mag=15.0), G(4, 200.0, offset(10), parent_id=None, mag=18.0),
            G(5, 300.0, 0.0, parent_id=None, mag=15.0), G(6, 300.0, offset(10), parent_id=None, mag=None),
        ], ["parent_id", "mag"])
        self.assertEqual(detect_pairs(P()), 3)                       # kept by default
        self.assertEqual(detect_pairs(P(drop_same_parent=True)), 2)  # 1-2 share a parent
        self.assertEqual(detect_pairs(P(max_mag_diff=1.5, drop_same_parent=True)), 1)   # 3-4 differ by 3 mag
        self.assertEqual(self.ids(), {(5, 6)})

    def test_chance_is_high_in_a_random_field_and_low_for_real_pairs(self):
        import numpy as np

        rng = np.random.default_rng(3)
        n = 4000   # a strip like the one of Case Study 01: pairs are chance alignments
        save_galaxies([G(i + 1, float(r), float(d)) for i, (r, d) in
                       enumerate(zip(rng.uniform(0, 120, n), rng.uniform(-0.01, 0.01, n)))])
        found = detect_pairs(P())
        self.assertGreater(found, 1000)
        self.assertGreater(Detection.objects.first().expected_chance / found, 0.85)
        # add 300 tight pairs: now there is a clear excess at small separations
        tight = []
        for k in range(300):
            r = float(rng.uniform(0, 120))
            tight += [G(10000 + 2 * k, r, 0.0), G(10001 + 2 * k, r, offset(4))]
        save_galaxies(tight)
        detect_pairs(P())
        close = [p.chance for p in Pair.objects.all() if p.separation_arcsec < 5]
        wide = [p.chance for p in Pair.objects.all() if p.separation_arcsec > 40]
        self.assertLess(sum(close) / len(close), 0.25)
        self.assertGreater(sum(wide) / len(wide), 0.8)

    def test_unknown_criterion_is_refused(self):
        with self.assertRaises(ValueError):
            P(criterion="magic")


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
        self.assertContains(response, "17 pairs")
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
        self.assertContains(response, "1 pair</a>")

    def test_import_only_then_check_needs_post(self):
        self.upload(SAMPLE.read_bytes(), option="imponly")
        self.assertEqual(Pair.objects.count(), 0)
        self.client.get(reverse("check"))
        self.assertEqual(Pair.objects.count(), 0)
        self.assertContains(self.client.post(reverse("check"), CHECK), "17 pairs")
        self.assertContains(self.client.post(reverse("check"), {**CHECK, "max_sep_arcsec": 5}), "No pair satisfies")
        self.assertEqual(Pair.objects.count(), 0)
        self.assertContains(self.client.post(reverse("check"), {**CHECK, "criterion": "x"}), "Select a valid choice")
        # the form opens with the criterion of the last run
        self.assertContains(self.client.get(reverse("check")), 'value="5.0"')

    def test_garbage_upload_shows_error(self):
        response = self.upload(b"this is not a catalogue\n")
        self.assertContains(response, "No valid")
        self.assertEqual(Galaxy.objects.count(), 0)

    def test_missing_file_shows_error(self):
        response = self.client.post(reverse("import_data"), {"source": "csv", "options": "imponly"})
        self.assertContains(response, "Choose a CSV file")

    def test_pagination(self):
        save_galaxies([G(i, i * 0.5, 0.0) for i in range(1, 251)])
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
        rows, skipped, _ = parse_catalog(galaxies)  # the export can be imported back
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

    def test_full_catalogue_through_the_views(self):
        text = (
            "objID,ra,dec,petroRad_r,r,parentID,z,zErr\n"
            "1,100.0,0.0,8.0,15.0,0,0.1000,0.0001\n"
            "2,100.0,0.00556,8.0,15.4,0,0.1005,0.0001\n"
            "3,200.0,0.0,8.0,15.0,0,0.10,0.0001\n"
            "4,200.0,0.00556,8.0,15.4,0,0.20,0.0001\n"
        )
        response = self.upload(text.encode())
        self.assertContains(response, "Optional columns found: radius, mag, parent_id, z.")
        self.assertContains(response, "2 pairs")
        table = self.client.get(reverse("view", args=["pairs"]))
        self.assertContains(table, "Physical pair (spectroscopic)")
        self.assertContains(table, "Projection (redshifts differ)")
        self.assertContains(table, "Criterion:")
        response = self.client.post(reverse("check"), {**CHECK, "criterion": "physical"})
        self.assertContains(response, "1 pair</a>")
        self.assertContains(self.client.get(reverse("display_pair", args=[Pair.objects.get().pk])), "37.0 kpc")
        self.assertContains(self.client.get(reverse("display_galaxy", args=[1])), "spectroscopic")
        exported = b"".join(self.client.get(reverse("download", args=["galaxies"])).streaming_content).decode()
        rows, skipped, fields = parse_catalog(exported)
        self.assertEqual((len(rows), skipped), (4, 0))
        self.assertEqual((rows[0]["z"], rows[0]["z_is_spec"], rows[0]["radius"]), (0.1, True, 8.0))
        pairs = b"".join(self.client.get(reverse("download", args=["pairs"])).streaming_content).decode()
        self.assertIn("rp_kpc,dv_kms,z_overlap,chance,status", pairs.splitlines()[0])
        self.assertTrue(pairs.splitlines()[1].endswith(",physical"))


class RealFieldTests(TestCase):
    """SDSS galaxies with r < 19 in RA 150-152, Dec 0-2 (SkyServer query of the README)."""

    FIELD = Path(settings.BASE_DIR) / "data" / "sdss_ra150-152_dec0-2.csv"

    def test_real_sdss_field(self):
        rows, skipped, fields = parse_catalog(self.FIELD.read_text())
        self.assertEqual((len(rows), skipped), (1498, 0))
        self.assertEqual(fields, ["radius", "mag", "parent_id", "z", "z_err", "z_is_spec"])
        self.assertEqual(sum(1 for r in rows if r["z_is_spec"]), 443)
        self.assertEqual(sum(1 for r in rows if r["z"] is None), 23)      # -9999 and empty
        save_galaxies(rows, fields)

        self.assertEqual(detect_pairs(P()), 387)
        run = Detection.objects.first()
        self.assertTrue(0.55 < run.expected_chance / run.pairs < 0.8)
        confirmed = {(p.obj_one.obj_id, p.obj_two.obj_id) for p in Pair.objects.filter(status=Pair.PHYSICAL)}
        self.assertEqual(len(confirmed), 3)

        # the same-parent filter throws away two of the three confirmed pairs
        detect_pairs(P(drop_same_parent=True))
        self.assertEqual(Pair.objects.filter(status=Pair.PHYSICAL).count(), 1)

        self.assertEqual(detect_pairs(P(criterion="physical")), 65)
        self.assertEqual(Pair.objects.filter(status=Pair.PHYSICAL).count(), 3)
