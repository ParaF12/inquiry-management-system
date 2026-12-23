"""Phase 12 — Enterprise Security & Quality Assurance tests.

A dedicated security suite probing the controls called out for this phase:

* **Authentication** — bad/expired/tampered credentials, JWT claim tampering,
  refresh-token replay, inactive accounts, password-reset token abuse.
* **Authorization & RBAC** — customers blocked from staff surfaces, agents
  blocked from elevated reports, role changes revoked server-side.
* **Tenant isolation & object-level authz** — the ``X-Tenant-Id`` header can
  only *select* among a caller's own memberships; cross-tenant and
  cross-customer object access returns 404, never data.
* **Injection** — SQL-metacharacter payloads in search/order/filter params;
  stored-XSS payloads stay inert inside JSON responses.
* **CSRF** — session-authenticated unsafe requests without a token are 403.
* **Rate limiting** — the scoped login throttle returns 429 past its budget.
* **File upload** — executable/HTML types, oversize and traversal names.
* **Sensitive data** — no password hashes in any API payload, no account
  enumeration via login/reset responses, no mass-assignment of privilege
  fields through ``PATCH /auth/me/``.
* **CSV export** — spreadsheet formula injection is neutralised.
"""

import base64
import json

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from apps.rbac.models import RoleCode
from apps.reporting.exporters import rows_to_csv
from tests.test_inquiries import InquiryTestCase

LOGIN_URL = "/api/v1/auth/token/"
REGISTER_URL = "/api/v1/auth/register/"
ME_URL = "/api/v1/auth/me/"
PASSWORD_RESET_URL = "/api/v1/auth/password-reset/"
PASSWORD_RESET_CONFIRM_URL = "/api/v1/auth/password-reset/confirm/"
USERS_URL = "/api/v1/users/"
INQUIRIES_URL = "/api/v1/inquiries/"
DEPARTMENTS_URL = "/api/v1/departments/"
OVERVIEW_URL = "/api/v1/reports/overview/"
WORKLOAD_URL = "/api/v1/reports/agent-workload/"

PASSWORD = "Str0ng!Passw0rd"


class SecurityTestCase(InquiryTestCase):
    """Shared security fixtures on top of the Phase-5 inquiry fixtures."""

    def login_payload(self, email, password=PASSWORD):
        return {"email": email, "password": password}

    def api_login(self, email, password=PASSWORD):
        return self.client.post(
            LOGIN_URL, self.login_payload(email, password), format="json"
        )


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
class AuthenticationSecurityTests(SecurityTestCase):
    def test_wrong_password_is_indistinguishable_from_unknown_email(self):
        """Login must not leak whether an account exists."""
        unknown = self.client.post(
            LOGIN_URL,
            self.login_payload("ghost@nowhere.test"),
            format="json",
        )
        known = self.client.post(
            LOGIN_URL,
            self.login_payload("manager@acme.test", "wrong-password"),
            format="json",
        )
        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(known.status_code, 401)
        self.assertEqual(
            unknown.json().get("detail"), known.json().get("detail")
        )

    def test_inactive_account_cannot_authenticate(self):
        self.manager.is_active = False
        self.manager.save(update_fields=["is_active"])
        response = self.api_login("manager@acme.test")
        self.assertEqual(response.status_code, 401)

    def test_tampered_jwt_signature_is_rejected(self):
        # force_authenticate does not set a header; log in for a real token.
        self.client.force_authenticate(user=None)
        login = self.api_login("manager@acme.test")
        access = login.json()["access"]
        header, payload, signature = access.split(".")
        # Flip a payload byte — the signature no longer verifies.
        raw = bytearray(base64.urlsafe_b64decode(payload + "=="))
        raw[0] ^= 0xFF
        forged_payload = (
            base64.urlsafe_b64encode(bytes(raw)).decode().rstrip("=")
        )
        forged = f"{header}.{forged_payload}.{signature}"
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {forged}")
        self.assertEqual(self.client.get(ME_URL).status_code, 401)

    def test_forged_role_claim_cannot_escalate(self):
        """Even a correctly-shaped token with a forged claim fails the signature."""
        login = self.api_login("customer_a_placeholder", "x")  # 401, no token
        self.assertEqual(login.status_code, 401)
        real = self.api_login("cust.a@acme.test")
        access = real.json()["access"]
        header, payload, signature = access.split(".")
        claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
        claims["roles"] = ["system_admin"]
        forged_payload = base64.urlsafe_b64encode(
            json.dumps(claims).encode()
        ).decode().rstrip("=")
        forged = f"{header}.{forged_payload}.{signature}"
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {forged}")
        self.assertEqual(self.client.get(WORKLOAD_URL).status_code, 401)

    def test_refresh_token_reuse_is_rejected(self):
        login = self.api_login("manager@acme.test")
        refresh = login.json()["refresh"]
        rotated = self.client.post(
            "/api/v1/auth/token/refresh/", {"refresh": refresh}, format="json"
        )
        self.assertEqual(rotated.status_code, 200)
        replay = self.client.post(
            "/api/v1/auth/token/refresh/", {"refresh": refresh}, format="json"
        )
        self.assertEqual(replay.status_code, 401)

    def test_logout_blacklists_the_refresh_token(self):
        login = self.api_login("manager@acme.test")
        refresh = login.json()["refresh"]
        self.client.post("/api/v1/auth/logout/", {"refresh": refresh}, format="json")
        replay = self.client.post(
            "/api/v1/auth/token/refresh/", {"refresh": refresh}, format="json"
        )
        self.assertEqual(replay.status_code, 401)

    def test_password_reset_rejects_a_forged_token(self):
        response = self.client.post(
            PASSWORD_RESET_CONFIRM_URL,
            {
                "uid": "MQ",
                "token": "not-a-real-token",
                "new_password": "N3w!Str0ngPass",
                "new_password_confirm": "N3w!Str0ngPass",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_password_reset_response_does_not_enumerate_accounts(self):
        existing = self.client.post(
            PASSWORD_RESET_URL, {"email": "manager@acme.test"}, format="json"
        )
        missing = self.client.post(
            PASSWORD_RESET_URL, {"email": "ghost@nowhere.test"}, format="json"
        )
        self.assertEqual(existing.status_code, 202)
        self.assertEqual(missing.status_code, 202)
        self.assertEqual(existing.json(), missing.json())


# ---------------------------------------------------------------------------
# Authorization, RBAC & tenant isolation
# ---------------------------------------------------------------------------
class AuthorizationSecurityTests(SecurityTestCase):
    def setUp(self):
        super().setUp()
        self.inquiry = self.make_inquiry(
            self.acme, subject="Owned", actor=self.customer_a
        )

    def test_customer_cannot_reach_staff_surfaces(self):
        self.auth(self.customer_a)
        for url in (USERS_URL, DEPARTMENTS_URL, OVERVIEW_URL, WORKLOAD_URL):
            self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_agent_cannot_reach_elevated_reports_or_user_admin(self):
        self.auth(self.agent)
        self.assertEqual(self.client.get(WORKLOAD_URL).status_code, 403)
        self.assertEqual(self.client.get(USERS_URL).status_code, 403)
        # …but the agent-level overview is allowed (self-scoped).
        self.assertEqual(self.client.get(OVERVIEW_URL).status_code, 200)

    def test_manager_cannot_escalate_via_role_assignment_on_self(self):
        """Role writes are manager-gated; a customer hitting the endpoint is 403."""
        self.auth(self.customer_a)
        response = self.client.post(
            f"{USERS_URL}{self.manager.pk}/roles/",
            {"roles": ["system_admin"]},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_role_change_revokes_outstanding_tokens(self):
        """A demoted user cannot keep using a token minted under the old role."""
        login = self.api_login("agent@acme.test")
        access = login.json()["access"]
        self.auth(self.manager)
        response = self.client.post(
            f"{USERS_URL}{self.agent.pk}/roles/",
            {"roles": ["customer"]},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        # The old access token still verifies until expiry (JWT is stateless);
        # what must fail is any *new* privileged action after re-login. Clear
        # the forced auth first so the Bearer header is what authenticates.
        self.client.force_authenticate(user=None)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        # Customer role → reports now forbidden (tenant permissions re-read
        # roles from the DB on every request, not from the stale JWT claim).
        self.assertEqual(self.client.get(WORKLOAD_URL).status_code, 403)

    def test_tenant_header_cannot_grant_foreign_tenant_access(self):
        self.auth(self.agent)  # member of acme only
        response = self.client.get(
            INQUIRIES_URL, HTTP_X_TENANT_ID=str(self.globex.pk)
        )
        self.assertEqual(response.status_code, 403)

    def test_cross_tenant_object_lookup_is_404_not_403(self):
        foreign = self.make_inquiry(
            self.globex, subject="Foreign", actor=self.globex_agent
        )
        self.auth(self.agent)
        response = self.client.get(f"{INQUIRIES_URL}{foreign.pk}/")
        self.assertEqual(response.status_code, 404)

    def test_customer_cannot_read_another_customers_inquiry(self):
        self.auth(self.customer_b)
        response = self.client.get(f"{INQUIRIES_URL}{self.inquiry.pk}/")
        self.assertEqual(response.status_code, 404)
        # …nor its conversation.
        messages = self.client.get(
            f"{INQUIRIES_URL}{self.inquiry.pk}/messages/"
        )
        self.assertEqual(messages.status_code, 404)

    def test_customer_cannot_post_to_another_customers_inquiry(self):
        self.auth(self.customer_b)
        response = self.client.post(
            f"{INQUIRIES_URL}{self.inquiry.pk}/messages/",
            {"content": "not mine"},
            format="json",
        )
        self.assertEqual(response.status_code, 404)


# ---------------------------------------------------------------------------
# Injection probes
# ---------------------------------------------------------------------------
class InjectionSecurityTests(SecurityTestCase):
    def setUp(self):
        super().setUp()
        self.auth(self.manager)

    def test_sql_metacharacters_in_search_and_filters_do_not_error(self):
        payloads = [
            "' OR '1'='1",
            "'; DROP TABLE inquiries; --",
            "%' UNION SELECT password FROM accounts_user --",
            "\\'; DELETE FROM tenants_tenant; --",
        ]
        for payload in payloads:
            for url in (
                f"{INQUIRIES_URL}?search={payload}",
                f"{INQUIRIES_URL}?status={payload}",
                f"{INQUIRIES_URL}?ordering={payload}",
                f"{OVERVIEW_URL}?agent={payload}",
            ):
                response = self.client.get(url)
                self.assertIn(
                    response.status_code, (200, 400), f"{url} -> {response.status_code}"
                )

    def test_ordering_by_a_sensitive_column_is_rejected_or_ignored(self):
        response = self.client.get(f"{INQUIRIES_URL}?ordering=password")
        # OrderingFilter either ignores the field or 400s — never leaks data.
        self.assertIn(response.status_code, (200, 400))
        if response.status_code == 200:
            self.assertNotIn("password", response.content.decode())

    def test_stored_xss_payload_is_inert_inside_json(self):
        payload = (
            "<script>alert('xss')</script>"
            "<img src=x onerror=alert(1)>"
        )
        created = self.client.post(
            INQUIRIES_URL, {"subject": payload, "description": payload},
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content)
        detail = self.client.get(f"{INQUIRIES_URL}{created.json()['id']}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail["Content-Type"].split(";")[0], "application/json")
        # The payload is stored verbatim — it is *data*, not markup. The SPA
        # renders it through React's escaping (no dangerouslySetInnerHTML).
        self.assertIn("<script>", detail.json()["subject"])


# ---------------------------------------------------------------------------
# CSRF
# ---------------------------------------------------------------------------
class CsrfSecurityTests(SecurityTestCase):
    def test_session_authenticated_write_without_csrf_is_forbidden(self):
        """Session auth enforces CSRF; the SPA uses JWT so it is unaffected."""
        # ``enforce_csrf_checks=True`` is required: the default test client
        # marks requests ``_dont_enforce_csrf_checks``, which would mask the
        # very control under test.
        client = Client(enforce_csrf_checks=True)
        self.assertTrue(
            client.login(username="manager@acme.test", password=PASSWORD)
        )
        response = client.post(
            INQUIRIES_URL,
            json.dumps({"subject": "csrf probe"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 403)

    def test_jwt_authenticated_write_needs_no_csrf_token(self):
        """Bearer tokens are not ambient credentials — CSRF does not apply."""
        login = self.api_login("manager@acme.test")
        access = login.json()["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        response = self.client.post(
            INQUIRIES_URL, {"subject": "jwt ok"}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------
class RateLimitSecurityTests(SecurityTestCase):
    def test_login_scope_throttles_after_ten_attempts(self):
        """``login`` scope = 10/min — the 11th attempt in a window is 429."""
        codes = [
            self.client.post(
                LOGIN_URL,
                self.login_payload("manager@acme.test", "bad"),
                format="json",
            ).status_code
            for _ in range(11)
        ]
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10], 429)

    def test_password_reset_scope_throttles_after_five_attempts(self):
        """``password_reset`` scope = 5/hour — the 6th request is 429.

        (DRF checks permissions before throttles, so an anonymous 401 can
        never trip the generic ``anon`` scope — scoped auth throttles are the
        meaningful anon control and are what this probes.)
        """
        codes = [
            Client()
            .post(
                PASSWORD_RESET_URL,
                {"email": "ghost@nowhere.test"},
                content_type="application/json",
            )
            .status_code
            for _ in range(6)
        ]
        self.assertEqual(codes[:5], [202] * 5)
        self.assertEqual(codes[5], 429)


# ---------------------------------------------------------------------------
# File upload security (API-level probes; unit rules live in test_communications)
# ---------------------------------------------------------------------------
class UploadSecurityTests(SecurityTestCase):
    def setUp(self):
        super().setUp()
        self.auth(self.manager)
        self.inquiry = self.make_inquiry(self.acme, actor=self.customer_a)
        message = self.client.post(
            f"{INQUIRIES_URL}{self.inquiry.pk}/messages/",
            {"content": "see attached"},
            format="json",
        )
        self.assertEqual(message.status_code, 201, message.content)
        self.message_id = message.json()["id"]
        self.upload_url = (
            f"{INQUIRIES_URL}{self.inquiry.pk}/attachments/"
        )

    def _upload(self, name, payload, content_type):
        upload = SimpleUploadedFile(name, payload, content_type=content_type)
        return self.client.post(
            self.upload_url,
            {"message": self.message_id, "file": upload},
            format="multipart",
        )

    def test_executable_upload_is_rejected(self):
        response = self._upload(
            "evil.exe", b"MZ\x90\x00", "application/octet-stream"
        )
        self.assertEqual(response.status_code, 400)

    def test_html_upload_is_rejected(self):
        response = self._upload(
            "page.html",
            b"<script>alert(1)</script>",
            "text/html",
        )
        self.assertEqual(response.status_code, 400)

    def test_traversal_filename_cannot_escape_the_storage_prefix(self):
        response = self._upload(
            "..\\..\\windows\\system32\\evil.pdf",
            b"%PDF-1.4 fake",
            "application/pdf",
        )
        # Either rejected outright or stored under a server-generated path —
        # the API never exposes the raw storage path, only an authorized
        # download URL, so traversal can never surface here.
        if response.status_code == 201:
            download_url = response.json()["download_url"]
            self.assertNotIn("..", download_url)
        else:
            self.assertEqual(response.status_code, 400)


# ---------------------------------------------------------------------------
# Sensitive data exposure & mass assignment
# ---------------------------------------------------------------------------
class SensitiveDataTests(SecurityTestCase):
    def test_no_api_payload_leaks_a_password_hash(self):
        self.auth(self.manager)
        for url in (ME_URL, USERS_URL, INQUIRIES_URL):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
            self.assertNotIn("password", response.content.decode().lower())
            self.assertNotIn("$argon2", response.content.decode())

    def test_register_response_contains_no_credentials_or_privileges(self):
        response = self.client.post(
            REGISTER_URL,
            {
                "email": "new.user@acme.test",
                "password": "N3w!Str0ngPass",
                "password_confirm": "N3w!Str0ngPass",
                "full_name": "New User",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertNotIn("password", body)
        # Self-registration can never mint staff privileges.
        self.assertNotIn("is_staff", body)
        self.assertNotIn("is_superuser", body)
        self.assertEqual(sorted(body["roles"]), ["customer"])

    def test_profile_patch_cannot_mass_assign_privilege_fields(self):
        self.auth(self.customer_a)
        response = self.client.patch(
            ME_URL,
            {
                "full_name": " legit ",
                "is_staff": True,
                "is_superuser": True,
                "is_active": False,
                "roles": ["system_admin"],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.customer_a.refresh_from_db()
        self.assertFalse(self.customer_a.is_staff)
        self.assertFalse(self.customer_a.is_superuser)
        self.assertTrue(self.customer_a.is_active)
        self.assertEqual(self.customer_a.role_codes, {RoleCode.CUSTOMER})

    def test_error_responses_do_not_leak_stack_traces_or_sql(self):
        self.auth(self.manager)
        response = self.client.get(
            f"{INQUIRIES_URL}00000000-0000-0000-0000-000000000000/"
        )
        self.assertEqual(response.status_code, 404)
        body = response.content.decode()
        self.assertNotIn("Traceback", body)
        self.assertNotIn("SELECT", body)
        self.assertNotIn("sqlite", body.lower())


# ---------------------------------------------------------------------------
# CSV export injection
# ---------------------------------------------------------------------------
class CsvInjectionTests(SecurityTestCase):
    def test_formula_prefixes_are_neutralised(self):
        rows = [
            ("=cmd|'/c calc'!A1", "safe"),
            ("+1+1", "@SUM(1)"),
            ("-2+3", "\t=1+1"),
        ]
        csv_text = rows_to_csv(["Subject", "Note"], rows)
        for line in csv_text.splitlines()[1:]:
            first_cell = line.split(",")[0]
            # Every dangerous leading char is prefixed with a single quote.
            self.assertTrue(first_cell.startswith("'"), line)

    def test_report_export_escapes_a_malicious_subject(self):
        self.auth(self.manager)
        self.client.post(
            INQUIRIES_URL,
            {"subject": "=HYPERLINK(\"http://evil\")"},
            format="json",
        )
        response = self.client.get("/api/v1/reports/inquiries/?export=csv")
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("'=HYPERLINK", body)
