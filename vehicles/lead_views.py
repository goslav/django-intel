import csv
import random
import secrets
import unicodedata
from urllib.parse import urlencode

from django.conf import settings
from django import forms
from django.core.paginator import Paginator
from django.contrib import messages
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .models import DirectoryLead, Dealer, LeadOutreach, LeadAdCount, DealerInventorySnapshot
from .services.dealer_intelligence import DealerAPIError, refresh_dealer


AD_BRACKETS = (
    ("up-to-10", "Up to 10", 0, 11),
    ("11-19", "11–19", 11, 20),
    ("20-30", "20–30", 20, 31),
    ("31-40", "31–40", 31, 41),
    ("40-60", "41–60", 41, 60),
    ("60-100", "60–100", 60, 100),
    ("100-150", "100–150", 100, 150),
    ("150-200", "150–200", 150, 201),
    ("over200", "Over 200", 201, None),
)


def ad_bracket(count):
    if count is None:
        return "unknown"
    return next(key for key, label, low, high in AD_BRACKETS if count >= low and (high is None or count < high))


class OutreachForm(forms.Form):
    status = forms.ChoiceField(choices=LeadOutreach.Status.choices)
    contacted_on = forms.DateField(required=False, input_formats=["%Y-%m-%d"])
    notes = forms.CharField(required=False, widget=forms.Textarea)

    def clean(self):
        data = super().clean()
        if data.get("status") == LeadOutreach.Status.CONTACTED:
            if not data.get("contacted_on"):
                self.add_error("contacted_on", "Select the date you reached out.")
        else:
            data["contacted_on"] = None
        return data


def _search_text(value):
    return "".join(
        char for char in unicodedata.normalize("NFKD", value.casefold().replace("đ", "dj"))
        if not unicodedata.combining(char)
    )


def _load_leads():
    source = settings.BASE_DIR / "exports" / "dealer_directory" / "dealers.csv"
    if settings.ON_RENDER or not source.exists():
        return list(DirectoryLead.objects.values("name", "city", "external_id", "storefront_url"))
    with source.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def lead_list(request, reached_out=False):
    leads = _load_leads()
    if reached_out:
        contacted = set(LeadOutreach.objects.filter(status="contacted").values_list("external_id", flat=True))
        leads = [lead for lead in leads if lead["external_id"] in contacted]
    total = len(leads)
    query = request.GET.get("q", "").strip()
    if query:
        needle = _search_text(query)
        leads = [lead for lead in leads if needle in _search_text(
            f"{lead['name']} {lead['city']} {lead['external_id']}"
        )]
    leads.sort(key=lambda lead: _search_text(lead["name"]))
    dealers = list(Dealer.objects.filter(source="polovniautomobili"))
    by_id = {dealer.external_id: dealer for dealer in dealers}
    by_url = {dealer.api_url.rstrip("/"): dealer for dealer in dealers}
    snapshots = {}
    for snapshot in DealerInventorySnapshot.objects.filter(status="completed", dealer_id__in=[d.pk for d in dealers]).order_by("dealer_id", "-observed_at", "-pk"):
        snapshots.setdefault(snapshot.dealer_id, snapshot)
    ad_counts = {row.external_id: row for row in LeadAdCount.objects.filter(
        external_id__in=[lead["external_id"] for lead in leads]
    )}
    outreach = {row.external_id: row for row in LeadOutreach.objects.filter(
        external_id__in=[lead["external_id"] for lead in leads]
    )}
    for lead in leads:
        lead["dealer"] = by_id.get(lead["external_id"]) or by_url.get(lead["storefront_url"].rstrip("/"))
        lead["outreach"] = outreach.get(lead["external_id"])
        dealer = lead["dealer"]
        snapshot = snapshots.get(dealer.pk) if dealer and dealer.is_active else None
        cached = ad_counts.get(lead["external_id"])
        lead["ad_count"] = snapshot.inventory_count if snapshot else cached.count if cached else None
        lead["ad_count_date"] = snapshot.observed_at if snapshot else cached.checked_at if cached else None
        lead["ad_count_source"] = "Snapshot" if snapshot else "Storefront"
        lead["ad_count_error"] = bool(cached and cached.error)
        lead["bracket"] = ad_bracket(lead["ad_count"])
    brackets = [{"key": key, "label": label, "count": sum(lead["bracket"] == key for lead in leads)}
                for key, label in [(key, label) for key, label, low, high in AD_BRACKETS] + [("unknown", "Unavailable / not checked")]]
    selected_brackets = [key for key in request.GET.getlist("bracket") if key in {item["key"] for item in brackets}]
    if selected_brackets:
        leads = [lead for lead in leads if lead["bracket"] in selected_brackets]
    sort_options = [("name_asc", "Name: A-Z"), ("name_desc", "Name: Z-A"),
                    ("city_asc", "City: A-Z"), ("city_desc", "City: Z-A"),
                    ("ads_desc", "Ads: highest first"), ("ads_asc", "Ads: lowest first"),
                    ("shuffle", "Shuffle")]
    if reached_out:
        sort_options += [("date_desc", "Reached out: newest first"), ("date_asc", "Reached out: oldest first")]
    sort = request.GET.get("sort", "date_desc" if reached_out else "name_asc")
    if sort not in dict(sort_options):
        sort = "name_asc"
    seed = request.GET.get("seed") or secrets.token_hex(8)
    if request.GET.get("reshuffle"):
        sort, seed = "shuffle", secrets.token_hex(8)
    if sort == "shuffle":
        random.Random(seed).shuffle(leads)
    elif sort.startswith("date_"):
        leads.sort(key=lambda lead: lead["outreach"].contacted_on.isoformat() if lead["outreach"].contacted_on else "", reverse=sort == "date_desc")
    elif sort.startswith("ads_"):
        direction = -1 if sort == "ads_desc" else 1
        leads.sort(key=lambda lead: (lead["ad_count"] is None, direction * (lead["ad_count"] or 0), _search_text(lead["name"])))
    else:
        field = "city" if sort.startswith("city_") else "name"
        leads.sort(key=lambda lead: (_search_text(lead[field]), _search_text(lead["name"]), lead["external_id"]), reverse=sort.endswith("desc"))
    filter_query = urlencode({"q": query, "bracket": selected_brackets, "sort": sort, "seed": seed}, doseq=True)
    if request.GET.get("download") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        filename = "leads-reached-out.csv" if reached_out else "leads.csv"
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response.write("\ufeff")
        writer = csv.writer(response)
        writer.writerow(["Name", "City", "Storefront URL", "Ads", "Count source", "Count date", "Tracking", "Outreach status", "Reached out on", "Notes"])
        def safe(value):
            text = str(value) if value is not None else ""
            return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) else text
        for lead in leads:
            contact = lead["outreach"]
            writer.writerow([safe(value) for value in [lead["name"], lead["city"], lead["storefront_url"], lead["ad_count"],
                lead["ad_count_source"] if lead["ad_count"] is not None else "",
                lead["ad_count_date"].date().isoformat() if lead["ad_count_date"] else "",
                "Tracking" if lead["dealer"] and lead["dealer"].is_active else "Not tracking",
                contact.get_status_display() if contact else "Yet to reach out",
                contact.contacted_on.isoformat() if contact and contact.contacted_on else "",
                contact.notes if contact else ""]])
        return response
    page = Paginator(leads, 100).get_page(request.GET.get("page"))
    return render(request, "vehicles/lead_list.html", {
        "page_obj": page, "total": total, "query": query,
        "reached_out": reached_out, "list_url": reverse("leads_reached_out" if reached_out else "lead_list"),
        "brackets": brackets, "selected_brackets": selected_brackets,
        "sort_options": sort_options, "sort": sort, "seed": seed, "filter_query": filter_query,
    })


@require_POST
def track_lead(request):
    lead = next((row for row in _load_leads() if row["external_id"] == request.POST.get("external_id")), None)
    if lead is None:
        raise Http404("Lead not found")
    dealer = Dealer.objects.filter(source="polovniautomobili").filter(
        Q(external_id=lead["external_id"]) | Q(api_url=lead["storefront_url"])
    ).order_by("pk").first()
    newly_tracked = dealer is None or not dealer.is_active
    if dealer is None:
        dealer, _ = Dealer.objects.get_or_create(
            source="polovniautomobili", external_id=lead["external_id"],
            defaults={"name": lead["name"], "api_url": lead["storefront_url"], "is_active": True},
        )
    if not dealer.is_active:
        dealer.is_active = True
        dealer.save(update_fields=["is_active", "updated_at"])
    if newly_tracked:
        try:
            snapshot = refresh_dealer(dealer)
        except DealerAPIError as exc:
            messages.error(request, f"{dealer.name} is tracked, but its initial snapshot failed: {exc}")
        else:
            messages.success(
                request,
                f"{dealer.name} is now tracked. Initial snapshot created with "
                f"{snapshot.inventory_count} active listings.",
            )
    else:
        messages.success(request, f"{dealer.name} is already tracked and included in daily snapshots.")
    params = {"q": request.POST.get("q", ""), "page": request.POST.get("page", "1")}
    if request.POST.get("bracket"):
        params["bracket"] = request.POST.getlist("bracket")
    for key in ("sort", "seed"):
        if request.POST.get(key):
            params[key] = request.POST[key]
    query = urlencode(params, doseq=True)
    route = "leads_reached_out" if request.POST.get("reached_out") == "1" else "lead_list"
    return redirect(f"{reverse(route)}?{query}")


@require_POST
def update_outreach(request):
    lead = next((row for row in _load_leads() if row["external_id"] == request.POST.get("external_id")), None)
    if lead is None:
        raise Http404("Lead not found")
    form = OutreachForm(request.POST)
    if form.is_valid():
        if "notes" not in request.POST:
            form.cleaned_data.pop("notes", None)
        outreach, _ = LeadOutreach.objects.update_or_create(external_id=lead["external_id"], defaults=form.cleaned_data)
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({
                "message": "Outreach and notes saved.",
                "contacted_on": outreach.contacted_on.isoformat() if outreach.contacted_on else "",
                "contacted_on_display": outreach.contacted_on.strftime("%d %b %Y") if outreach.contacted_on else "?",
            })
        messages.success(request, f"Outreach saved for {lead['name']}.")
    else:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"message": " ".join(error for errors in form.errors.values() for error in errors)}, status=400)
        messages.error(request, " ".join(error for errors in form.errors.values() for error in errors))
    params = {"q": request.POST.get("q", ""), "page": request.POST.get("page", "1")}
    if request.POST.get("bracket"):
        params["bracket"] = request.POST.getlist("bracket")
    for key in ("sort", "seed"):
        if request.POST.get(key):
            params[key] = request.POST[key]
    query = urlencode(params, doseq=True)
    route = "leads_reached_out" if request.POST.get("reached_out") == "1" else "lead_list"
    return redirect(f"{reverse(route)}?{query}")
