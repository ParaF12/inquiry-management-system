"""Custom user model and auth endpoint tests."""

from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import User


class UserModelTests(TestCase):
    def test_create_user_normalises_email_and_hashes_password(self):
        user = User.objects.create_user(
            email="Agent@Example.com", password="Str0ng!pass123"
        )
        self.assertEqual(user.email, "Agent@example.com")
        self.assertTrue(user.check_password("Str0ng!pass123"))
        self.assertTrue(user.is_active)
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_create_user_requires_email(self):
        with self.assertRaises(ValueError):
            User.objects.create_user(email="", password="Str0ng!pass123")

    def test_create_superuser_sets_flags(self):
        user = User.objects.create_superuser(
            email="admin@example.com", password="Str0ng!pass123"
        )
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)

    def test_display_name_falls_back_to_email(self):
        user = User.objects.create_user(email="x@example.com", password="Str0ng!pass123")
        self.assertEqual(user.display_name, "x@example.com")


class MeEndpointTests(TestCase):
    url = "/api/v1/auth/me/"

    def setUp(self):
        self.client = APIClient()

    def test_requires_authentication(self):
        response = self.client.get(self.url)
        self.assertIn(response.status_code, (401, 403))

    def test_error_envelope_is_problem_details(self):
        response = self.client.get(self.url)
        payload = response.json()
        self.assertIn("title", payload)
        self.assertIn("status", payload)
        self.assertIn("detail", payload)

    def test_returns_current_user(self):
        user = User.objects.create_user(
            email="agent@example.com",
            password="Str0ng!pass123",
            full_name="Agent Smith",
        )
        self.client.force_authenticate(user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["email"], "agent@example.com")
        self.assertEqual(payload["full_name"], "Agent Smith")
