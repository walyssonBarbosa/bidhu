from django import forms
from django.conf import settings

SOURCES = (("csv", "CSV File"), ("sql", "SDSS SQL Form"))
IMPORT_OPTIONS = (("imponly", "Import Only"), ("impchec", "Import & Check for Pairs"))


class ImportDataForm(forms.Form):
    source = forms.ChoiceField(choices=SOURCES, widget=forms.RadioSelect, initial="csv")
    file = forms.FileField(required=False, help_text="One galaxy per line: objID,ra,dec. A header may add petroRad_r, mag, parentID, z, zErr, photoz, photozErr.")
    sql = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 6, "cols": 70}),
        help_text="The query must return objID, ra, dec; petroRad_r, mag, parentID, z, zErr, photoz and photozErr are used when present.",
    )
    options = forms.ChoiceField(choices=IMPORT_OPTIONS, widget=forms.RadioSelect, initial="impchec")

    def clean(self):
        cleaned = super().clean()
        source = cleaned.get("source")
        if source == "csv":
            upload = cleaned.get("file")
            if not upload:
                self.add_error("file", "Choose a CSV file.")
            elif upload.size > settings.MAX_CATALOG_BYTES:
                self.add_error("file", "The file is too large.")
        elif source == "sql" and not cleaned.get("sql", "").strip():
            self.add_error("sql", "Type a SQL query.")
        return cleaned


class ContactForm(forms.Form):
    contact_name = forms.CharField(label="Name")
    contact_email = forms.EmailField(label="Email")
    content = forms.CharField(label="Message", widget=forms.Textarea)


CRITERIA = (
    ("angular", "Angular separation (fixed limit)"),
    ("size", "Scaled by size: separation up to factor x (radius 1 + radius 2)"),
    ("physical", "Physical: projected separation in kpc, needs redshifts"),
)


class DetectionForm(forms.Form):
    criterion = forms.ChoiceField(choices=CRITERIA, widget=forms.RadioSelect)
    max_sep_arcsec = forms.FloatField(
        label="Maximum separation (arcsec)", min_value=0.01, max_value=3600,
        help_text="Angular criterion; also used by the size criterion for galaxies without a radius.",
    )
    size_factor = forms.FloatField(label="Size factor", min_value=0.01, max_value=100)
    rp_max_kpc = forms.FloatField(label="Maximum projected separation (kpc)", min_value=0.1, max_value=5000)
    dv_max_kms = forms.FloatField(
        label="Maximum velocity difference (km/s)", min_value=1, max_value=100000,
        help_text="Used to label pairs as physical or projection whenever both redshifts are known.",
    )
    max_mag_diff = forms.FloatField(
        label="Maximum magnitude difference", min_value=0, max_value=30, required=False,
        help_text="Optional. 1.5 mag keeps flux ratios up to about 1:4.",
    )
    drop_same_parent = forms.BooleanField(
        label="Drop pairs deblended from the same SDSS parent object", required=False,
        help_text="Removes pieces of one galaxy, but also real close pairs, which SDSS usually blends under one parent.",
    )
