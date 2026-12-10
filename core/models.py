import math

from django.db import models


class Galaxy(models.Model):
    obj_id = models.BigIntegerField(unique=True)
    ra = models.FloatField(help_text="Right ascension, degrees")
    dec = models.FloatField(help_text="Declination, degrees")
    # Optional columns; each one enables a better pair criterion.
    radius = models.FloatField(null=True, blank=True, help_text="Angular radius, arcseconds (e.g. petroRad_r)")
    mag = models.FloatField(null=True, blank=True, help_text="Apparent magnitude")
    parent_id = models.BigIntegerField(null=True, blank=True, help_text="SDSS parentID of the deblended object")
    z = models.FloatField(null=True, blank=True, help_text="Redshift")
    z_err = models.FloatField(null=True, blank=True, help_text="Redshift uncertainty")
    z_is_spec = models.BooleanField(default=False, help_text="True for a spectroscopic redshift")

    class Meta:
        ordering = ["id"]
        verbose_name_plural = "galaxies"

    def __str__(self):
        return f"{self.obj_id}:{self.ra}:{self.dec}"


class Pair(models.Model):
    PHYSICAL = "physical"
    COMPATIBLE = "compatible"
    NOT_PHYSICAL = "not_physical"
    UNKNOWN = "unknown"
    STATUS = (
        (PHYSICAL, "Physical pair (spectroscopic)"),
        (COMPATIBLE, "Redshifts compatible"),
        (NOT_PHYSICAL, "Projection (redshifts differ)"),
        (UNKNOWN, "No redshift"),
    )

    obj_one = models.ForeignKey(Galaxy, related_name="pairs_as_one", on_delete=models.CASCADE)
    obj_two = models.ForeignKey(Galaxy, related_name="pairs_as_two", on_delete=models.CASCADE)
    distance = models.FloatField(help_text="Angular separation, radians")
    rp_kpc = models.FloatField(null=True, blank=True, help_text="Projected separation, kpc")
    dv_kms = models.FloatField(null=True, blank=True, help_text="Velocity difference, km/s")
    z_overlap = models.FloatField(null=True, blank=True, help_text="Agreement of the two redshifts given their uncertainties, 0 to 1")
    chance = models.FloatField(null=True, blank=True, help_text="Share of pairs at this separation expected by chance")
    status = models.CharField(max_length=12, choices=STATUS, default=UNKNOWN)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["obj_one", "obj_two"], name="unique_pair"),
        ]

    def __str__(self):
        return f"{self.obj_one.obj_id}:{self.obj_two.obj_id}:{self.distance}"

    @property
    def separation_arcsec(self):
        return math.degrees(self.distance) * 3600.0

    @property
    def center(self):
        """Midpoint (ra, dec) in degrees, safe across the 0/360 boundary."""
        ra1, ra2 = self.obj_one.ra, self.obj_two.ra
        delta = (ra2 - ra1 + 180.0) % 360.0 - 180.0
        return (ra1 + delta / 2.0) % 360.0, (self.obj_one.dec + self.obj_two.dec) / 2.0


class Detection(models.Model):
    """One run of the pair search; the Pair table holds the latest run."""

    created = models.DateTimeField(auto_now_add=True)
    params = models.JSONField()
    galaxies = models.IntegerField()
    pairs = models.IntegerField()
    expected_chance = models.FloatField(null=True, blank=True, help_text="Pairs expected from chance alignment")

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"{self.created:%Y-%m-%d %H:%M} {self.params.get('criterion')}: {self.pairs} pairs"
