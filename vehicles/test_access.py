from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Invitation


class AccessTests(TestCase):
    def test_overview_admin_visibility(self):
        user = User.objects.create_user("viewer")
        for staff, admin in [(False, False), (True, False), (True, True)]:
            user.is_staff, user.is_superuser = staff, admin
            user.save()
            self.client.force_login(user)
            response = self.client.get("/")
            for item in ('href="/admin/"', 'Administration', 'Invitations'):
                if admin:
                    self.assertContains(response, item)
                else:
                    self.assertNotContains(response, item)

    def test_private_pages(self):
        for url in ("/", "/dealers/1/", "/market/", "/leads/", "/vehicles/"):
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), "/login/?next=" + url)
        self.assertEqual(self.client.post("/leads/track/").status_code, 302)

    def test_login_and_logout(self):
        credentials = dict(username="reader", password="test-only-pass")
        User.objects.create_user(**credentials)
        self.assertContains(self.client.post("/login/", dict(credentials, password="wrong")), "Sign-in failed")
        self.assertRedirects(self.client.post("/login/", dict(credentials, next="/dealers/")), "/dealers/")
        self.assertContains(self.client.get("/"), "Sign out")
        self.assertRedirects(self.client.post("/logout/"), "/login/")
        self.assertRedirects(self.client.get("/"), "/login/?next=/")

    def invite(self):
        invitation = Invitation.objects.create(label="Reader")
        url = reverse("accept_invitation", args=[invitation.token])
        self.assertRedirects(self.client.get(url), "/accounts/signup/")
        return url

    def test_direct_signup_closed(self):
        url = "/accounts/signup/"
        self.assertContains(self.client.get(url), "Invitation required")
        self.client.post(url, {"username": "direct", "password1": "Example-test-5291",
                               "password2": "Example-test-5291"})
        self.assertFalse(User.objects.exists())

    def test_expired_and_revoked(self):
        url = self.invite()
        Invitation.objects.update(expires_at=timezone.now())
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertContains(self.client.get("/accounts/signup/"), "Invitation required")
        self.invite()
        Invitation.objects.all().delete()
        self.assertContains(self.client.get("/accounts/signup/"), "Invitation required")

    def test_admin_link(self):
        self.client.force_login(User.objects.create_superuser("owner"))
        invitation = Invitation.objects.create(label="Reader")
        response = self.client.get(reverse("admin:vehicles_invitation_changelist"))
        self.assertContains(response, f"http://testserver/invite/{invitation.token}/")

    def test_registration(self):
        url = self.invite()
        other = Client()
        other.get(url)
        self.assertContains(self.client.get("/accounts/signup/"), "Create account")
        password = "Example-test-5291"
        response = self.client.post("/accounts/signup/", {
            "username": "newreader", "password1": password, "password2": password,
        })
        self.assertRedirects(response, "/")
        self.assertEqual(other.get(url).status_code, 403)
        self.assertContains(other.get("/accounts/signup/"), "Invitation required")
        user = User.objects.get(username="newreader")
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertEqual(self.client.get("/admin/").status_code, 302)
        self.assertEqual(self.client.get("/dealers/").status_code, 200)

    def test_google_setup_pending(self):
        self.invite()
        for page in ("/login/", "/accounts/signup/"):
            response = self.client.get(page)
            self.assertContains(response, "Continue with Google")
            self.assertContains(response, 'disabled aria-describedby="google-status"')

    def test_google_registration_redirect(self):
        from allauth.socialaccount.models import SocialApp

        SocialApp.objects.create(provider="google", name="Google", client_id="test", secret="test")
        self.invite()
        for page in ("/login/", "/accounts/signup/"):
            page_response = self.client.get(page)
            self.assertContains(page_response, "Continue with Google")
            self.assertNotContains(page_response, "google-status")
        self.assertRedirects(self.google_callback(), "/")
        self.assertIsNotNone(Invitation.objects.get().used_at)
        user = User.objects.get(email="reader@example.com")
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertEqual(self.client.get("/dealers/").status_code, 200)

    def test_google_without_invitation(self):
        from allauth.socialaccount.models import SocialApp

        SocialApp.objects.create(provider="google", name="Google", client_id="test", secret="test")
        self.google_callback()
        self.assertFalse(User.objects.exists())

    def google_callback(self):
        response = self.client.post("/accounts/google/login/")
        self.assertTrue(response.url.startswith("https://accounts.google.com/"))
        self.assertIn("state=", response.url)
        self.assertIn("code_challenge=", response.url)
        from unittest.mock import patch
        from urllib.parse import parse_qs, urlsplit

        state = parse_qs(urlsplit(response.url).query)["state"][0]
        profile = {"sub": "12345", "email": "reader@example.com", "email_verified": True}
        with (
            patch("allauth.socialaccount.providers.oauth2.client.OAuth2Client.get_access_token",
                  return_value={"access_token": "test", "id_token": "test"}),
            patch("allauth.socialaccount.providers.google.views._verify_and_decode", return_value=profile),
        ):
            return self.client.get("/accounts/google/login/callback/", {"state": state, "code": "test"})
