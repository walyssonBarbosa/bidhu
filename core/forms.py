from django import forms
from django.conf import settings

SOURCES = (("csv", "CSV File"), ("sql", "SDSS SQL Form"))
IMPORT_OPTIONS = (("imponly", "Import Only"), ("impchec", "Import & Check for Pairs"))


class ImportDataForm(forms.Form):
    source = forms.ChoiceField(choices=SOURCES, widget=forms.RadioSelect, initial="csv")
    file = forms.FileField(required=False, help_text="One galaxy per line: objID,ra,dec")
    sql = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 6, "cols": 70}),
        help_text="The query must return objID, ra, dec as its first three columns.",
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
