"""Minimal client for the SDSS SkyServer SQL search service."""
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings


class SDSSError(Exception):
    """The SkyServer request failed or returned an error message."""


def run_query(sql):
    """Run ``sql`` on SkyServer and return the CSV text of the answer."""
    params = urllib.parse.urlencode({"cmd": sql, "format": "csv"})
    url = f"{settings.SDSS_SQL_URL}?{params}"
    try:
        with urllib.request.urlopen(url, timeout=settings.SDSS_TIMEOUT) as response:
            text = response.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise SDSSError(f"Could not reach SkyServer: {exc}") from exc
    head = text.lstrip()[:200].lower()
    if head.startswith("error") or head.startswith("<"):
        raise SDSSError("SkyServer rejected the query. Check the SQL syntax.")
    return text
