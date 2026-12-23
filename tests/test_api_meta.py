"""API meta tests: OpenAPI schema availability and API versioning."""

from django.test import TestCase


class SchemaTests(TestCase):
    def test_openapi_schema_is_served(self):
        response = self.client.get("/api/schema/")
        self.assertEqual(response.status_code, 200)


class VersioningTests(TestCase):
    def test_unknown_api_version_is_not_routed(self):
        # Only v1 is registered; an unknown version must not resolve.
        response = self.client.get("/api/v2/auth/me/")
        self.assertEqual(response.status_code, 404)
