from collections import defaultdict
from datetime import timedelta
from statistics import median

from django.db.models import Min
from django.utils import timezone

from vehicles.models import DealerInventorySnapshot, DealerListingMembership


def fast_moving_stock(dealer=None, *, as_of=None):
    as_of = as_of or timezone.now()
    baselines = dict(DealerInventorySnapshot.objects.filter(
        status="completed", observed_at__lte=as_of,
    ).values("dealer_id").annotate(first=Min("observed_at")).values_list("dealer_id", "first"))
    memberships = DealerListingMembership.objects.filter(
        is_relevant=True, is_currently_present=False,
        disappeared_at__gte=as_of - timedelta(days=90), disappeared_at__lte=as_of,
        listing__repeated_listing_of__isnull=True,
        listing__repeated_listings__isnull=True,
    ).select_related("dealer", "listing")
    if dealer is not None:
        memberships = memberships.filter(dealer=dealer)
    else:
        memberships = memberships.filter(dealer__is_active=True).exclude(dealer__inventory_type="new")
    groups = defaultdict(list)
    fast_ads = []
    for membership in memberships:
        baseline = baselines.get(membership.dealer_id)
        if baseline is None or membership.first_seen_at <= baseline:
            continue
        days = (membership.disappeared_at - membership.first_seen_at).total_seconds() / 86400
        if days < 0:
            continue
        key = (membership.listing.make.strip().casefold(), membership.listing.model.strip().casefold())
        row = {"membership": membership, "days": days}
        groups[key].append(row)
        if days <= 14:
            fast_ads.append(row)
    models = []
    for rows in groups.values():
        listing = rows[0]["membership"].listing
        models.append({"make": listing.make, "model": listing.model,
                       "count": len(rows), "median_days": median(row["days"] for row in rows),
                       "fast_count": sum(row["days"] <= 14 for row in rows)})
    models.sort(key=lambda row: (row["median_days"], -row["count"], row["make"], row["model"]))
    fast_ads.sort(key=lambda row: (row["days"], -row["membership"].disappeared_at.timestamp()))
    return {"models": models[:20], "ads": fast_ads[:30], "fast_count": len(fast_ads),
            "sample_count": sum(len(rows) for rows in groups.values())}
