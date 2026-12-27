from django.contrib.auth.models import User
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Dealer, DealerListingMembership, Listing
from .services.dealer_intelligence import ingest_dealer_inventory
from .services.fast_moving_stock import fast_moving_stock


class FastMovingStockTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_user("reader"))

        self.dealer = Dealer.objects.create(name="Test dealer", source="test", external_id="1")
        self.start = timezone.now() - timedelta(days=20)

    def capture(self, day, ids):
        records = [dict(external_id=pk, make="Ford", model="Focus", year=2020,
                        mileage=10000, fuel="diesel", asking_price="12000") for pk in ids]
        return ingest_dealer_inventory(self.dealer, records, observed_at=self.start + timedelta(days=day))

    def test_baseline_exclusion_duration_ranking_and_active_ads(self):
        self.capture(0, ["baseline"])
        self.capture(1, ["baseline", "fast", "slow", "active"])
        self.capture(4, ["slow", "active"])
        self.capture(18, ["active"])
        result = fast_moving_stock(self.dealer)
        self.assertEqual(result["sample_count"], 2)
        self.assertEqual(result["fast_count"], 1)
        self.assertEqual(result["ads"][0]["days"], 3)
        self.assertEqual(result["models"][0]["median_days"], 10)
        response = self.client.get(reverse("dealers:fast_moving"))
        self.assertContains(response, "Fast-moving stock")
        self.assertContains(response, "Ford Focus")
        self.assertContains(self.client.get(reverse("dealers:detail", args=[self.dealer.pk])), "Fast-moving stock")

    def test_excluded_relisted_and_returning_ads_are_omitted(self):
        self.capture(0, [])
        self.capture(1, ["excluded", "old", "returning"])
        self.capture(3, [])
        self.capture(4, ["replacement", "returning"])
        DealerListingMembership.objects.filter(listing__external_id="excluded").update(is_relevant=False)
        Listing.objects.filter(external_id="replacement").update(
            repeated_listing_of=Listing.objects.get(external_id="old"))
        self.assertEqual(fast_moving_stock(self.dealer)["sample_count"], 0)

    def test_exact_threshold_and_window(self):
        self.capture(0, [])
        self.capture(1, ["fast"])
        self.capture(15, [])
        self.assertEqual(fast_moving_stock(self.dealer)["fast_count"], 1)
        self.assertEqual(fast_moving_stock(self.dealer, as_of=self.start + timedelta(days=106))["sample_count"], 0)
