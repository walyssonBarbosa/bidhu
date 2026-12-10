import csv

from django.conf import settings
from django.core.mail import EmailMessage
from django.core.paginator import Paginator
from django.db.models import Max, Min
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_http_methods

from dataclasses import asdict

from .forms import ContactForm, DetectionForm, ImportDataForm
from .models import Detection, Galaxy, Pair
from .sdss import SDSSError, run_query
from .services import DetectionParams, detect_pairs, parse_catalog, save_galaxies

PAGE_SIZE = 100


def home(request):
    return render(request, "index.html")


def about(request):
    return render(request, "about.html")


@require_http_methods(["GET", "POST"])
def contact(request):
    if request.method != "POST":
        return render(request, "contact.html", {"form": ContactForm(), "message": "neutral"})
    form = ContactForm(request.POST)
    if not form.is_valid():
        return render(request, "contact.html", {"form": form, "message": "neutral"})
    body = render_to_string("contact_template.txt", form.cleaned_data)
    email = EmailMessage(
        "New message - BIDHU",
        body,
        to=[settings.CONTACT_EMAIL],
        reply_to=[form.cleaned_data["contact_email"]],
    )
    try:
        # send() returns 0 when there is no recipient (BIDHU_CONTACT_EMAIL unset).
        sent = email.send()
    except Exception:  # SMTP and network failures are shown to the visitor
        sent = 0
    return render(request, "contact.html", {"message": "success" if sent else "error"})


@require_http_methods(["GET", "POST"])
def import_data(request):
    if request.method != "POST":
        return render(request, "import_data.html", {"form": ImportDataForm()})
    form = ImportDataForm(request.POST, request.FILES)
    if not form.is_valid():
        return render(request, "import_data.html", {"form": form})

    if form.cleaned_data["source"] == "csv":
        text = form.cleaned_data["file"].read().decode("utf-8", errors="replace")
    else:
        try:
            text = run_query(form.cleaned_data["sql"])
        except SDSSError as exc:
            form.add_error("sql", str(exc))
            return render(request, "import_data.html", {"form": form})

    rows, skipped, fields = parse_catalog(text)
    if not rows:
        form.add_error(None, "No valid 'objID,ra,dec' line was found in the data.")
        return render(request, "import_data.html", {"form": form})

    context = {
        "done": True,
        "galaxies": save_galaxies(rows, fields),
        "read": len(rows),
        "skipped": skipped,
        "extra": ", ".join(f for f in fields if f not in ("z_err", "z_is_spec")),
        "checked": form.cleaned_data["options"] == "impchec",
    }
    if context["checked"]:
        context["pairs"] = detect_pairs()
    return render(request, "import_data.html", context)


@require_http_methods(["GET", "POST"])
def check(request):
    total = Galaxy.objects.count()
    if request.method != "POST":
        form = DetectionForm(initial=asdict(DetectionParams.current()))
        return render(request, "check.html", {"total": total, "form": form})
    form = DetectionForm(request.POST)
    if not form.is_valid():
        return render(request, "check.html", {"total": total, "form": form})
    pairs = detect_pairs(DetectionParams.from_dict(form.cleaned_data))
    return render(
        request, "check.html",
        {"total": total, "done": True, "pairs": pairs, "run": Detection.objects.first()},
    )


class _Echo:
    def write(self, value):
        return value


def _text(value):
    return "" if value is None else repr(value)


def _pair_rows():
    yield [
        "obj1", "ra1", "dec1", "obj2", "ra2", "dec2", "separacao", "separacao_arcsec",
        "rp_kpc", "dv_kms", "z_overlap", "chance", "status",
    ]
    for p in Pair.objects.select_related("obj_one", "obj_two").iterator(chunk_size=2000):
        yield [
            p.obj_one.obj_id, repr(p.obj_one.ra), repr(p.obj_one.dec),
            p.obj_two.obj_id, repr(p.obj_two.ra), repr(p.obj_two.dec),
            repr(p.distance), f"{p.separation_arcsec:.4f}",
            _text(p.rp_kpc), _text(p.dv_kms), _text(p.z_overlap), _text(p.chance), p.status,
        ]


def _galaxy_rows():
    yield ["objID", "ra", "dec", "radius", "mag", "parentID", "z", "zErr", "z_is_spec"]
    fields = ("obj_id", "ra", "dec", "radius", "mag", "parent_id", "z", "z_err", "z_is_spec")
    for row in Galaxy.objects.values_list(*fields).iterator(chunk_size=2000):
        yield [row[0], repr(row[1]), repr(row[2]), *(_text(v) for v in row[3:5]),
               "" if row[5] is None else row[5], _text(row[6]), _text(row[7]), int(row[8])]


EXPORTS = {"pairs": _pair_rows, "galaxies": _galaxy_rows}


def download(request, kind):
    if kind not in EXPORTS:
        raise Http404
    writer = csv.writer(_Echo())
    response = StreamingHttpResponse(
        (writer.writerow(row) for row in EXPORTS[kind]()), content_type="text/csv"
    )
    response["Content-Disposition"] = f'attachment; filename="catalog_{kind}.csv"'
    return response


def view(request, kind):
    if kind == "galaxies":
        queryset = Galaxy.objects.all()
    elif kind == "pairs":
        queryset = Pair.objects.select_related("obj_one", "obj_two")
    else:
        raise Http404
    page = Paginator(queryset, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(request, "table.html", {"kind": kind, "page": page, "run": Detection.objects.first()})


def display_galaxy(request, obj_id):
    galaxy = get_object_or_404(Galaxy, obj_id=obj_id)
    return render(request, "display.html", {"galaxy": galaxy, "img_url": settings.SDSS_IMG_URL})


def display_pair(request, pk):
    pair = get_object_or_404(Pair.objects.select_related("obj_one", "obj_two"), pk=pk)
    ra, dec = pair.center
    return render(
        request,
        "display.html",
        {"pair": pair, "center_ra": ra, "center_dec": dec, "img_url": settings.SDSS_IMG_URL},
    )


def display_chart(request):
    total = Galaxy.objects.count()
    if not total:
        return render(request, "statistics.html", {"empty": True})
    in_pair = set(Pair.objects.values_list("obj_one_id", flat=True))
    in_pair.update(Pair.objects.values_list("obj_two_id", flat=True))
    series = {
        "galaxies": {"ids": [], "ra": [], "dec": []},
        "pairs": {"ids": [], "ra": [], "dec": []},
    }
    for pk, obj_id, ra, dec in Galaxy.objects.values_list("id", "obj_id", "ra", "dec").iterator():
        target = series["pairs" if pk in in_pair else "galaxies"]
        target["ids"].append(str(obj_id))
        target["ra"].append(ra)
        target["dec"].append(dec)
    series["range"] = Galaxy.objects.aggregate(
        ra_min=Min("ra"), ra_max=Max("ra"), dec_min=Min("dec"), dec_max=Max("dec")
    )
    return render(
        request,
        "statistics.html",
        {"series": series, "total_galaxies": total, "total_pairs": Pair.objects.count()},
    )
