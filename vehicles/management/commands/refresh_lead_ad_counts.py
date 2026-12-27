import re
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
from bs4 import BeautifulSoup
from django.core.management.base import BaseCommand
from django.utils import timezone

from vehicles.lead_views import _load_leads
from vehicles.models import LeadAdCount
from vehicles.sources.polovni_automobili.search_results import USER_AGENT


def parse_ad_count(html):
    soup = BeautifulSoup(html, "html.parser")
    text = soup.get_text(" ", strip=True)
    match = re.search(r"Prikazano\s+od\s+\d+\s+do\s+\d+\s+oglasa\s+od\s+ukupno\s+([\d.]+)", text)
    if match:
        return int(match.group(1).replace(".", ""))
    if soup.find("h1") and "Trenutno nema oglasa koji odgovaraju" in text:
        return 0
    raise ValueError("Storefront ad count not found")


class Command(BaseCommand):
    help = "Fetch and cache advertised counts for lead storefronts; resume today's successful checks."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int)

    def handle(self, *args, **options):
        checked = set(LeadAdCount.objects.filter(checked_at__date=timezone.localdate(), error="").values_list("external_id", flat=True))
        leads = [lead for lead in _load_leads() if lead["external_id"] not in checked]
        if options["limit"]:
            leads = leads[:options["limit"]]
        success = failures = 0
        with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=20, follow_redirects=True) as client:
            def fetch(lead):
                try:
                    response = client.get(lead["storefront_url"])
                    response.raise_for_status()
                    return lead, parse_ad_count(response.content), ""
                except (httpx.HTTPError, ValueError) as exc:
                    return lead, None, str(exc)[:300]
                finally:
                    time.sleep(0.3)

            with ThreadPoolExecutor(max_workers=4) as pool:
                for index, (lead, count, error) in enumerate(pool.map(fetch, leads), 1):
                    LeadAdCount.objects.update_or_create(external_id=lead["external_id"], defaults={
                        "count": count, "checked_at": timezone.now(), "error": error,
                    })
                    failures += bool(error)
                    success += not bool(error)
                    if index % 50 == 0 or index == len(leads):
                        self.stdout.write(f"Checked {index}/{len(leads)}: {success} counts saved, {failures} unavailable", ending="\n")
                        self.stdout.flush()
