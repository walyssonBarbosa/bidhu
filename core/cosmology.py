"""Distances in a flat Lambda-CDM universe (no radiation term)."""
import numpy as np

C_KMS = 299792.458
_GRID = np.concatenate(([0.0], np.geomspace(1e-5, 12.0, 6000)))


def angular_diameter_distance_kpc(z, H0=70.0, Om0=0.3):
    """Angular-diameter distance in kpc for redshift ``z`` (scalar or array).

    ``separation_in_radians * distance`` gives the projected separation.
    """
    inv_e = 1.0 / np.sqrt(Om0 * (1.0 + _GRID) ** 3 + (1.0 - Om0))
    steps = np.diff(_GRID) * (inv_e[1:] + inv_e[:-1]) / 2.0
    comoving = np.concatenate(([0.0], np.cumsum(steps))) * (C_KMS / H0) * 1000.0  # kpc
    z = np.asarray(z, dtype=float)
    return np.interp(z, _GRID, comoving) / (1.0 + z)


def velocity_difference_kms(z1, z2):
    """Rest-frame line-of-sight velocity difference between two redshifts."""
    z1 = np.asarray(z1, dtype=float)
    z2 = np.asarray(z2, dtype=float)
    return C_KMS * np.abs(z1 - z2) / (1.0 + (z1 + z2) / 2.0)
