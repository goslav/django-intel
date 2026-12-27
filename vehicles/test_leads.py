from django.contrib.auth.models import User
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from .models import Dealer, LeadOutreach, LeadAdCount
from django.utils import timezone
from vehicles.management.commands.refresh_lead_ad_counts import parse_ad_count
from vehicles.services.dealer_intelligence import DealerAPIError


class LeadTrackingTests(TestCase):
    def test_outreach_async_save_and_validation(self):
        response = self.client.post(reverse('update_outreach'), {
            'external_id': 'example-dealer', 'status': 'contacted',
            'contacted_on': '2026-09-14', 'notes': 'Follow up tomorrow',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['contacted_on_display'], '14 Sep 2026')
        self.assertEqual(LeadOutreach.objects.get().notes, 'Follow up tomorrow')
        response = self.client.post(reverse('update_outreach'), {
            'external_id': 'example-dealer', 'status': 'contacted', 'notes': 'Invalid update',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        self.assertIn('Select the date', response.json()['message'])
        self.assertEqual(LeadOutreach.objects.get().notes, 'Follow up tomorrow')
        response = self.client.post(reverse('update_outreach'), {
            'external_id': 'example-dealer', 'status': 'pending',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.json()['contacted_on_display'], '?')

    def test_notes_persist_on_both_pages_and_export(self):
        import csv
        import io

        notes = 'Call next week.\nInterested in <inventory> reports.'
        response = self.client.post(reverse('update_outreach'), {
            'external_id': 'example-dealer', 'status': 'pending', 'notes': notes,
        }, follow=True)
        self.assertEqual(LeadOutreach.objects.get().notes, notes)
        self.assertContains(response, 'Interested in &lt;inventory&gt; reports.')
        self.assertFalse(Dealer.objects.exists())
        self.client.post(reverse('update_outreach'), {
            'external_id': 'example-dealer', 'status': 'contacted', 'contacted_on': '2026-09-14',
        })
        self.assertEqual(LeadOutreach.objects.get().notes, notes)
        self.assertContains(self.client.get(reverse('leads_reached_out')), 'Call next week.')
        response = self.client.get('/leads/?download=csv')
        rows = list(csv.DictReader(io.StringIO(response.content.decode('utf-8-sig'))))
        self.assertEqual(rows[0]['Notes'], notes)
        self.client.post(reverse('update_outreach'), {
            'external_id': 'example-dealer', 'status': 'contacted',
            'contacted_on': '2026-09-14', 'notes': '',
        })
        self.assertEqual(LeadOutreach.objects.get().notes, '')

    def test_csv_exports_all_matching_rows_and_contacted_page(self):
        import csv
        import io
        leads = [{"external_id": str(i), "name": f"Dealer {i}", "city": "Beograd", "storefront_url": f"https://www.polovniautomobili.com/{i}"} for i in range(105)]
        with patch("vehicles.lead_views._load_leads", side_effect=lambda: [dict(row) for row in leads]):
            response = self.client.get('/leads/?download=csv&page=2')
            rows = list(csv.DictReader(io.StringIO(response.content.decode('utf-8-sig'))))
            self.assertEqual(len(rows), 105)
            self.assertIn('attachment', response['Content-Disposition'])
            LeadOutreach.objects.create(external_id='1', status='contacted', contacted_on='2026-09-10')
            LeadOutreach.objects.create(external_id='2', status='contacted', contacted_on='2026-09-14')
            LeadOutreach.objects.create(external_id='3', status='disqualified')
            response = self.client.get(reverse('leads_reached_out'))
            self.assertEqual([row['external_id'] for row in response.context['page_obj']], ['2', '1'])
            self.assertContains(response, '14 Sep 2026')
            response = self.client.get('/leads/reached-out/?download=csv&q=Dealer+2')
            rows = list(csv.DictReader(io.StringIO(response.content.decode('utf-8-sig'))))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['Reached out on'], '2026-09-14')

    def test_multiple_brackets_sorting_and_stable_shuffle(self):
        leads = [{"external_id": str(i), "name": name, "city": city, "storefront_url": f"https://www.polovniautomobili.com/{i}"}
                 for i, name, city in [(1, "Alpha", "Zemun"), (2, "Beta", "Beograd"), (3, "Gamma", "Nis"), (4, "Delta", "Sabac")]]
        for i, count in [(1, 25), (2, 45), (3, 150)]:
            LeadAdCount.objects.create(external_id=str(i), count=count, checked_at=timezone.now())
        with patch("vehicles.lead_views._load_leads", side_effect=lambda: [dict(row) for row in leads]):
            def ids(params):
                return [row['external_id'] for row in self.client.get('/leads/', params).context['page_obj']]
            self.assertEqual(ids({'bracket': ['20-30', '40-60'], 'sort': 'ads_desc'}), ['2', '1'])
            self.assertEqual(ids({'sort': 'ads_asc'}), ['1', '2', '3', '4'])
            self.assertEqual(ids({'sort': 'ads_desc'}), ['3', '2', '1', '4'])
            self.assertEqual(ids({'sort': 'city_asc'}), ['2', '3', '4', '1'])
            self.assertEqual(ids({'sort': 'name_desc'}), ['3', '4', '2', '1'])
            self.assertEqual(ids({'sort': 'shuffle', 'seed': 'fixed'}), ids({'sort': 'shuffle', 'seed': 'fixed'}))

    def test_bracket_boundaries_and_filter(self):
        from vehicles.lead_views import ad_bracket
        expected = {0: "up-to-10", 10: "up-to-10", 11: "11-19", 19: "11-19", 20: "20-30", 30: "20-30", 31: "31-40", 39: "31-40", 40: "31-40", 41: "40-60", 60: "60-100", 100: "100-150", 150: "150-200", 200: "150-200", 201: "over200", None: "unknown"}
        for count, bracket in expected.items():
            self.assertEqual(ad_bracket(count), bracket)
        LeadAdCount.objects.create(external_id="example-dealer", count=40, checked_at=timezone.now())
        self.assertContains(self.client.get('/leads/?bracket=31-40'), 'Example Dealer')
        self.assertNotContains(self.client.get('/leads/?bracket=20-30'), 'Example Dealer')
        self.assertNotContains(self.client.get('/leads/?bracket=40-60'), 'Example Dealer')
        response = self.client.post(reverse('update_outreach'), {'external_id': 'example-dealer', 'status': 'pending', 'bracket': '40-60'})
        self.assertRedirects(response, '/leads/?q=&page=1&bracket=40-60')

    def test_ad_count_parser_distinguishes_zero_and_unknown(self):
        self.assertEqual(parse_ad_count('<p>Prikazano od 1 do 25 oglasa od ukupno 123</p>'), 123)
        self.assertEqual(parse_ad_count('<h1>Dealer</h1><p>Trenutno nema oglasa koji odgovaraju tvojim kriterijumima.</p>'), 0)
        with self.assertRaises(ValueError):
            parse_ad_count('<h1>Access denied</h1>')

    def test_cached_zero_and_unavailable_counts(self):
        row = LeadAdCount.objects.create(external_id="example-dealer", count=0, checked_at=timezone.now())
        self.assertContains(self.client.get(reverse("lead_list")), '<strong>0</strong>', html=True)
        row.count = None
        row.error = "HTTP 403"
        row.save()
        self.assertContains(self.client.get(reverse("lead_list")), 'Unavailable')

    def setUp(self):
        self.client.force_login(User.objects.create_user("reader"))

        self.lead = {"name": "Example Dealer", "city": "Beograd", "external_id": "example-dealer",
                     "storefront_url": "https://www.polovniautomobili.com/example-dealer"}
        patcher = patch("vehicles.lead_views._load_leads", return_value=[self.lead])
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_add_and_repeat_preserve_one_tracked_dealer(self):
        self.assertContains(self.client.get(reverse("lead_list")), "Not tracking")
        with patch("vehicles.lead_views.refresh_dealer") as refresh:
            refresh.return_value.inventory_count = 12
            for _ in range(2):
                response = self.client.post(reverse("track_lead"), {"external_id": "example-dealer", "q": "Example", "page": "1"})
                self.assertRedirects(response, "/leads/?q=Example&page=1")
        refresh.assert_called_once()
        dealer = Dealer.objects.get()
        self.assertTrue(dealer.is_active)
        self.assertEqual(dealer.api_url, self.lead["storefront_url"])
        response = self.client.get(reverse("lead_list"))
        self.assertContains(response, "View dealer snapshots")
        self.assertNotContains(response, "Add to dealers")

    def test_reactivate_matching_url_without_overwriting_existing_details(self):
        dealer = Dealer.objects.create(name="Existing name", source="polovniautomobili", external_id="legacy-id", api_url=self.lead["storefront_url"], is_active=False)
        with patch("vehicles.lead_views.refresh_dealer") as refresh:
            refresh.return_value.inventory_count = 3
            self.client.post(reverse("track_lead"), {"external_id": "example-dealer"})
        refresh.assert_called_once_with(dealer)
        dealer.refresh_from_db()
        self.assertTrue(dealer.is_active)
        self.assertEqual(dealer.name, "Existing name")
        self.assertEqual(Dealer.objects.count(), 1)

    def test_snapshot_failure_keeps_dealer_tracked_and_reports_error(self):
        with patch("vehicles.lead_views.refresh_dealer", side_effect=DealerAPIError("storefront unavailable")):
            response = self.client.post(
                reverse("track_lead"), {"external_id": "example-dealer"}, follow=True,
            )
        self.assertTrue(Dealer.objects.get().is_active)
        self.assertContains(response, "initial snapshot failed")

    def test_invalid_lead_and_get_cannot_create_dealers(self):
        self.assertEqual(self.client.get(reverse("track_lead")).status_code, 405)
        self.assertEqual(self.client.post(reverse("track_lead"), {"external_id": "unknown"}).status_code, 404)
        self.assertFalse(Dealer.objects.exists())

    def test_outreach_date_persists_and_disqualification_clears_date(self):
        self.assertContains(self.client.get(reverse("lead_list")), "Yet to reach out")
        response = self.client.post(reverse("update_outreach"), {
            "external_id": "example-dealer", "status": "contacted", "contacted_on": "2026-09-14",
        }, follow=True)
        self.assertContains(response, 'value="2026-09-14"')
        outreach = LeadOutreach.objects.get()
        self.assertEqual(outreach.contacted_on.isoformat(), "2026-09-14")
        self.client.post(reverse("update_outreach"), {
            "external_id": "example-dealer", "status": "disqualified", "contacted_on": "2026-09-14",
        })
        outreach.refresh_from_db()
        self.assertEqual(outreach.status, "disqualified")
        self.assertIsNone(outreach.contacted_on)
        self.assertFalse(Dealer.objects.exists())

    def test_outreach_invalid_inputs_do_not_write(self):
        for status, date in [("contacted", ""), ("contacted", "bad-date"), ("invalid", "")]:
            self.client.post(reverse("update_outreach"), {
                "external_id": "example-dealer", "status": status, "contacted_on": date,
            })
        self.assertFalse(LeadOutreach.objects.exists())
        self.assertEqual(self.client.get(reverse("update_outreach")).status_code, 405)
        self.assertEqual(self.client.post(reverse("update_outreach"), {
            "external_id": "unknown", "status": "pending",
        }).status_code, 404)
