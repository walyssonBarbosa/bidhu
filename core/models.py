import math

from django.db import models


class Galaxy(models.Model):
    obj_id = models.BigIntegerField(unique=True)
    ra = models.FloatField(help_text="Right ascension, degrees")
    dec = models.FloatField(help_text="Declination, degrees")

    class Meta:
        ordering = ["id"]
        verbose_name_plural = "galaxies"

    def __str__(self):
        return f"{self.obj_id}:{self.ra}:{self.dec}"


class Pair(models.Model):
    obj_one = models.ForeignKey(Galaxy, related_name="pairs_as_one", on_delete=models.CASCADE)
    obj_two = models.ForeignKey(Galaxy, related_name="pairs_as_two", on_delete=models.CASCADE)
    distance = models.FloatField(help_text="Angular separation, radians")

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
