"""Authentication endpoint tests.

Covers: registration, login success/invalid/inactive, token refresh + rotation,
expired/invalid tokens, logout blacklisting, protected endpoints, profile
update, password change and the password-reset workflow.
"""

from datetime import timedelta
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.services import request_password_reset
from apps.rbac.models import RoleCode

User = get_user_model()

PASSWORD = "Str0ng!Passw0rd"
LOGIN_URL = "/api/v1/auth/token/"
REFRESH_URL = "/api/v1/auth/token/refresh/"
REGISTER_URL = "/api/v1/auth/register/"
ME_URL = "/api/v1/auth/me/"
LOGOUT_URL = "/api/v1/auth/logout/"
PASSWORD_RESET_URL = "/api/v1/auth/password-reset/"
PASSWORD_RESET_CONFIRM_URL = "/api/v1/auth/password-reset/confirm/"


class AuthTestCase(TestCase):
    """Shared setup: fresh throttle cache per test."""

    def setUp(self):
        cache.clear()
        self.client = APIClient()

    def _create_user(self, **kwargs):
        kwargs.setdefault("email", "agent@example.com")
        kwargs.setdefault("password", PASSWORD)
        return User.objects.create_user(**kwargs)

    def _login(self, email="agent@example.com", password=PASSWORD):
        return self.client.post(
            LOGIN_URL, {"email": email, "password": password}, format="json"
        )


class RegistrationTests(AuthTestCase):
    def test_register_success_assigns_customer_role(self):
        response = self.client.post(
            REGISTER_URL,
            {
                "email": "New.User@Example.com",
                "full_name": "New User",
                "password": PASSWORD,
                "password_confirm": PASSWORD,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertNotIn("password", response.json())
        # Emails are normalised (domain lower-cased) on creation.
        user = User.objects.get(email="New.User@example.com")
        self.assertTrue(user.check_password(PASSWORD))
        self.assertIn(RoleCode.CUSTOMER, user.role_codes)

    def test_register_duplicate_email_rejected(self):
        self._create_user()
        response = self.client.post(
            REGISTER_URL,
            {
                "email": "agent@example.com",
                "password": PASSWORD,
                "password_confirm": PASSWORD,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_register_password_mismatch_rejected(self):
        response = self.client.post(
            REGISTER_URL,
            {
                "email": "x@example.com",
                "password": PASSWORD,
                "password_confirm": "Different!Pass1",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_register_weak_password_rejected(self):
        response = self.client.post(
            REGISTER_URL,
            {
                "email": "x@example.com",
                "password": "123",
                "password_confirm": "123",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)


class LoginTests(AuthTestCase):
    def test_login_success_returns_tokens_and_profile(self):
        self._create_user(full_name="Agent Smith")
        response = self._login()
        self.assertEqual(response.status_code, 200, response.content)
        payload = response.json()
        self.assertIn("access", payload)
        self.assertIn("refresh", payload)
        self.assertEqual(payload["user"]["email"], "agent@example.com")
        self.assertNotIn("password", payload["user"])

    def test_login_invalid_credentials_rejected(self):
        self._create_user()
        response = self._login(password="WrongPass!123")
        self.assertEqual(response.status_code, 401)

    def test_login_inactive_user_rejected(self):
        self._create_user(is_active=False)
        response = self._login()
        self.assertEqual(response.status_code, 401)

    def test_login_missing_fields_rejected(self):
        response = self.client.post(LOGIN_URL, {"email": "a@b.com"}, format="json")
        self.assertEqual(response.status_code, 400)


class TokenRefreshTests(AuthTestCase):
    def test_refresh_returns_new_access_token(self):
        self._create_user()
        refresh = self._login().json()["refresh"]
        response = self.client.post(REFRESH_URL, {"refresh": refresh}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())

    def test_refresh_rotates_and_blacklists_old_token(self):
        self._create_user()
        refresh = self._login().json()["refresh"]

        rotated = self.client.post(
            REFRESH_URL, {"refresh": refresh}, format="json"
        )
        self.assertEqual(rotated.status_code, 200)
        new_refresh = rotated.json()["refresh"]
        self.assertNotEqual(refresh, new_refresh)

        # The original refresh token is now blacklisted (reuse detection).
        reuse = self.client.post(REFRESH_URL, {"refresh": refresh}, format="json")
        self.assertEqual(reuse.status_code, 401)

        # The rotated token still works.
        again = self.client.post(
            REFRESH_URL, {"refresh": new_refresh}, format="json"
        )
        self.assertEqual(again.status_code, 200)

    def test_expired_access_token_rejected(self):
        user = self._create_user()
        token = AccessToken.for_user(user)
        token.set_exp(lifetime=timedelta(seconds=-1))
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        response = self.client.get(ME_URL)
        self.assertEqual(response.status_code, 401)

    def test_garbage_token_rejected(self):
        self.client.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")
        response = self.client.get(ME_URL)
        self.assertEqual(response.status_code, 401)


class LogoutTests(AuthTestCase):
    def test_logout_blacklists_refresh_token(self):
        self._create_user()
        refresh = self._login().json()["refresh"]

        response = self.client.post(
            LOGOUT_URL, {"refresh": refresh}, format="json"
        )
        self.assertEqual(response.status_code, 205)

        reuse = self.client.post(REFRESH_URL, {"refresh": refresh}, format="json")
        self.assertEqual(reuse.status_code, 401)


class ProtectedEndpointTests(AuthTestCase):
    def test_me_requires_authentication(self):
        response = self.client.get(ME_URL)
        self.assertEqual(response.status_code, 401)

    def test_me_with_valid_token(self):
        self._create_user(full_name="Agent Smith")
        access = self._login().json()["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        response = self.client.get(ME_URL)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["email"], "agent@example.com")

    def test_update_own_profile(self):
        self._create_user()
        access = self._login().json()["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        response = self.client.patch(
            ME_URL, {"full_name": "Renamed Agent"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["full_name"], "Renamed Agent")
        # Read-only fields are not writable via the profile endpoint.
        self.assertEqual(response.json()["email"], "agent@example.com")

    def test_change_password_requires_auth(self):
        response = self.client.post(
            "/api/v1/auth/me/password/",
            {
                "old_password": PASSWORD,
                "new_password": "N3w!Passw0rd",
                "new_password_confirm": "N3w!Passw0rd",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 401)

    def test_change_password_updates_credentials(self):
        self._create_user()
        access = self._login().json()["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        new_password = "N3w!Passw0rd"
        response = self.client.post(
            "/api/v1/auth/me/password/",
            {
                "old_password": PASSWORD,
                "new_password": new_password,
                "new_password_confirm": new_password,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 204, response.content)
        self.client.credentials()
        self.assertEqual(self._login(password=new_password).status_code, 200)

    def test_change_password_wrong_old_password_rejected(self):
        self._create_user()
        access = self._login().json()["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        response = self.client.post(
            "/api/v1/auth/me/password/",
            {
                "old_password": "TotallyWrong!1",
                "new_password": "N3w!Passw0rd",
                "new_password_confirm": "N3w!Passw0rd",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)


class PasswordResetTests(AuthTestCase):
    def test_request_sends_email_for_existing_user(self):
        self._create_user()
        response = self.client.post(
            PASSWORD_RESET_URL, {"email": "agent@example.com"}, format="json"
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(len(mail.outbox), 1)

    def test_request_does_not_leak_unknown_email(self):
        response = self.client.post(
            PASSWORD_RESET_URL, {"email": "nobody@example.com"}, format="json"
        )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(len(mail.outbox), 0)

    def test_confirm_resets_password(self):
        self._create_user()
        link = request_password_reset("agent@example.com")
        params = parse_qs(urlparse(link).query)
        new_password = "Res3t!Passw0rd"
        response = self.client.post(
            PASSWORD_RESET_CONFIRM_URL,
            {
                "uid": params["uid"][0],
                "token": params["token"][0],
                "new_password": new_password,
                "new_password_confirm": new_password,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.client.credentials()
        self.assertEqual(self._login(password=new_password).status_code, 200)

    def test_confirm_rejects_bad_token(self):
        self._create_user()
        link = request_password_reset("agent@example.com")
        params = parse_qs(urlparse(link).query)
        response = self.client.post(
            PASSWORD_RESET_CONFIRM_URL,
            {
                "uid": params["uid"][0],
                "token": "invalid-token",
                "new_password": "Res3t!Passw0rd",
                "new_password_confirm": "Res3t!Passw0rd",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)
