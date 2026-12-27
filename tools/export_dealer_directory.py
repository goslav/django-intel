"""Export the public dealer directory without enabling inventory tracking."""
import csv
import json
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

BASE = "https://www.polovniautomobili.com/auto-prodavci"
OUTPUT = Path(__file__).resolve().parents[1] / "exports" / "dealer_directory"


def parse_page(html):
    soup = BeautifulSoup(html, "html.parser")
    count = re.search(r"Prikazano od (\d+) do (\d+) prodavaca od ukupno (\d+)", soup.get_text(" ", strip=True))
    if count is None:
        raise ValueError("Directory result count missing; refusing an incomplete export.")
    rows = []
    for heading in soup.select("a[href] h3"):
        anchor = heading.find_parent("a")
        url = urlsplit(urljoin(BASE, anchor["href"]))
        city = anchor.find("span")
        rows.append({"name": heading.get_text(" ", strip=True),
                     "city": city.get_text(" ", strip=True) if city else "",
                     "external_id": url.path.strip("/"),
                     "storefront_url": f"{url.scheme}://{url.netloc}{url.path.rstrip('/')}"})
    start, end, total = map(int, count.groups())
    if len(rows) != max(0, end - start + 1):
        raise ValueError(f"Expected {end-start+1} dealers, parsed {len(rows)}.")
    return rows, total


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    dealers = {}
    totals = []
    page = 1
    last_page = 1
    with httpx.Client(headers={"User-Agent": "DjangoMarketIntel/0.1 (+local dealership market research)"}, timeout=30, follow_redirects=True) as client:
        while page <= last_page:
            response = client.get(BASE, params={"page": page})
            response.raise_for_status()
            rows, total = parse_page(response.content)
            totals.append(total)
            last_page = max(last_page, math.ceil(total / 20))
            if not rows:
                raise ValueError(f"No dealers on page {page} before end of directory.")
            for row in rows:
                dealers[row["storefront_url"]] = row
            (OUTPUT / "progress.json").write_text(json.dumps({"last_page_completed": page, "reported_total": total, "dealers": list(dealers.values())}, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Page {page}/{last_page}: {len(dealers)} unique dealers (reported total {total})", flush=True)
            page += 1
            time.sleep(0.5)
    rows = sorted(dealers.values(), key=lambda row: row["name"].casefold())
    metadata = {"source_url": BASE, "collected_at": datetime.now(timezone.utc).isoformat(), "pages_collected": page-1, "reported_totals": sorted(set(totals)), "unique_dealers": len(rows), "count_matches": len(rows) == totals[-1], "dealers": rows}
    (OUTPUT / "dealers.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    with (OUTPUT / "dealers.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["name", "city", "external_id", "storefront_url"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"Exported {len(rows)} dealers. Count matches directory: {metadata['count_matches']}", flush=True)


if __name__ == "__main__":
    main()
