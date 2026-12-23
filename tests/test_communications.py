"""Phase 6 — customer communication module tests.

Covers the conversation system end to end, with a focus on the security
invariants called out for this phase:

* **Internal notes are never visible to a customer** — enforced at the selector
  (query) level, so an internal note and its attachments are invisible to a
  customer even by primary key, and a customer can never author one.
* **Secure file uploads** — extension/content-type whitelisting, a hard size
  ceiling, server-generated storage paths, and an authorized download endpoint.

Both layers are exercised: unit tests for the pure model/service/selector rules,
and integration tests through the nested inquiry API (customer vs. agent
visibility, read/unread state, tenant isolation).
"""

import shutil
import tempfile
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from apps.communications import selectors, services
from apps.communications.models import (
    MAX_ATTACHMENT_SIZE,
    MessageReadStatus,
    MessageType,
    attachment_upload_path,
    validate_attachment_file,
)
from apps.communications.models import InquiryAttachment
from apps.tenants.context import set_current_tenant
from tests.test_inquiries import InquiryTestCase


def _png(name="receipt.png", payload=b"\x89PNG\r\n\x1a\nfake"):
    return SimpleUploadedFile(name, payload, content_type="image/png")


class CommunicationTestCase(InquiryTestCase):
    """Adds an inquiry owned by ``customer_a`` plus URL helpers."""

    def setUp(self):
        super().setUp()
        # An inquiry raised by customer_a (so it is visible to them, not to
        # customer_b), and a separate inquiry owned by customer_b.
        self.inquiry = self.make_inquiry(
            self.acme, subject="VPN down", actor=self.customer_a
        )
        self.other_inquiry = self.make_inquiry(
            self.acme, subject="Printer jam", actor=self.customer_b
        )

    # -- URL helpers -----------------------------------------------------
    def messages_url(self, inquiry):
        return f"/api/v1/inquiries/{inquiry.id}/messages/"

    def read_url(self, inquiry):
        return f"/api/v1/inquiries/{inquiry.id}/messages/read/"

    def attachments_url(self, inquiry):
        return f"/api/v1/inquiries/{inquiry.id}/attachments/"

    def download_url(self, inquiry, attachment):
        return (
            f"/api/v1/inquiries/{inquiry.id}"
            f"/attachments/{attachment.id}/download/"
        )

    def post_message(self, inquiry, content, **extra):
        payload = {"content": content}
        payload.update(extra)
        return self.client.post(
            self.messages_url(inquiry), payload, format="json"
        )


# ---------------------------------------------------------------------------
# Unit — models, validators and the upload path policy
# ---------------------------------------------------------------------------
class AttachmentValidationUnitTests(CommunicationTestCase):
    def test_accepts_a_whitelisted_file(self):
        # Should not raise.
        validate_attachment_file(_png())

    def test_rejects_disallowed_extension(self):
        upload = SimpleUploadedFile(
            "malware.exe", b"MZ", content_type="application/octet-stream"
        )
        with self.assertRaises(ValidationError):
            validate_attachment_file(upload)

    def test_rejects_disallowed_content_type(self):
        upload = SimpleUploadedFile(
            "invoice.pdf", b"%PDF-1.4", content_type="application/x-msdownload"
        )
        with self.assertRaises(ValidationError):
            validate_attachment_file(upload)

    def test_rejects_oversized_file(self):
        upload = SimpleUploadedFile(
            "big.png",
            b"0" * (MAX_ATTACHMENT_SIZE + 1),
            content_type="image/png",
        )
        with self.assertRaises(ValidationError):
            validate_attachment_file(upload)

    def test_rejects_empty_file(self):
        upload = SimpleUploadedFile("empty.png", b"", content_type="image/png")
        with self.assertRaises(ValidationError):
            validate_attachment_file(upload)

    def test_upload_path_is_server_generated_and_tenant_namespaced(self):
        instance = SimpleNamespace(
            tenant_id="11111111-1111-1111-1111-111111111111",
            message=SimpleNamespace(
                inquiry_id="22222222-2222-2222-2222-222222222222"
            ),
        )
        path = attachment_upload_path(instance, "invoice.pdf")
        self.assertTrue(
            path.startswith(
                "attachments/11111111-1111-1111-1111-111111111111/"
                "22222222-2222-2222-2222-222222222222/"
            )
        )
        self.assertTrue(path.endswith(".pdf"))
        # The client filename must never appear in the stored path.
        self.assertNotIn("invoice", path)

    def test_upload_path_neutralises_traversal_and_unknown_suffix(self):
        instance = SimpleNamespace(
            tenant_id="t1", message=SimpleNamespace(inquiry_id="i1")
        )
        path = attachment_upload_path(instance, "../../etc/passwd")
        self.assertNotIn("..", path)
        self.assertNotIn("passwd", path)
        self.assertNotIn("/etc/", path)


# ---------------------------------------------------------------------------
# Unit — message type authorization & the internal-note invariant
# ---------------------------------------------------------------------------
class MessageServiceUnitTests(CommunicationTestCase):
    def setUp(self):
        super().setUp()
        set_current_tenant(self.acme)

    def test_customer_message_is_defaulted_for_a_customer(self):
        message = services.post_message(
            inquiry=self.inquiry, sender=self.customer_a, content="Hello"
        )
        self.assertEqual(message.message_type, MessageType.CUSTOMER)
        self.assertFalse(message.is_internal)
        self.assertTrue(message.is_visible_to_customers)

    def test_agent_defaults_to_agent_reply(self):
        message = services.post_message(
            inquiry=self.inquiry, sender=self.agent, content="Looking into it"
        )
        self.assertEqual(message.message_type, MessageType.AGENT_REPLY)

    def test_customer_cannot_post_an_internal_note(self):
        with self.assertRaises(services.MessagePermissionError):
            services.post_message(
                inquiry=self.inquiry,
                sender=self.customer_a,
                content="sneaky",
                is_internal=True,
            )

    def test_internal_note_is_not_visible_to_customers(self):
        internal = services.post_message(
            inquiry=self.inquiry,
            sender=self.agent,
            content="internal only",
            is_internal=True,
        )
        self.assertEqual(internal.message_type, MessageType.INTERNAL)
        self.assertFalse(internal.is_visible_to_customers)

    def test_selector_hides_internal_notes_from_the_customer_only(self):
        services.post_message(
            inquiry=self.inquiry, sender=self.customer_a, content="hi"
        )
        services.post_message(
            inquiry=self.inquiry, sender=self.agent, content="reply"
        )
        services.post_message(
            inquiry=self.inquiry,
            sender=self.agent,
            content="secret",
            is_internal=True,
        )

        customer_view = selectors.list_messages(
            self.inquiry, user=self.customer_a
        )
        agent_view = selectors.list_messages(self.inquiry, user=self.agent)
        self.assertEqual(customer_view.count(), 2)
        self.assertEqual(agent_view.count(), 3)
        self.assertFalse(
            customer_view.filter(message_type=MessageType.INTERNAL).exists()
        )

    def test_unread_count_only_counts_visible_messages(self):
        services.post_message(
            inquiry=self.inquiry, sender=self.agent, content="reply"
        )
        services.post_message(
            inquiry=self.inquiry,
            sender=self.agent,
            content="secret",
            is_internal=True,
        )
        # The customer sees only the agent reply (1 unread), never the internal.
        self.assertEqual(
            selectors.unread_count(self.inquiry, user=self.customer_a), 1
        )

    def test_marking_read_skips_internal_notes(self):
        services.post_message(
            inquiry=self.inquiry, sender=self.agent, content="reply"
        )
        internal = services.post_message(
            inquiry=self.inquiry,
            sender=self.agent,
            content="secret",
            is_internal=True,
        )
        services.mark_conversation_read(self.inquiry, self.customer_a)
        self.assertFalse(
            MessageReadStatus.all_objects.filter(message=internal).exists()
        )
        self.assertEqual(
            selectors.unread_count(self.inquiry, user=self.customer_a), 0
        )


# ---------------------------------------------------------------------------
# Integration — conversation API: posting & visibility
# ---------------------------------------------------------------------------
class MessageApiVisibilityTests(CommunicationTestCase):
    def test_customer_can_post_a_message_to_their_own_inquiry(self):
        self.auth(self.customer_a)
        response = self.post_message(self.inquiry, "Please help")
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(body["message_type"], MessageType.CUSTOMER)
        self.assertFalse(body["is_internal"])
        self.assertIn("created_at", body)
        self.assertEqual(body["sender"]["email"], "cust.a@acme.test")

    def test_customer_cannot_forge_an_internal_note(self):
        self.auth(self.customer_a)
        response = self.post_message(
            self.inquiry, "sneaky", is_internal=True
        )
        self.assertEqual(response.status_code, 400, response.content)

    def test_customer_cannot_forge_a_typed_internal_note(self):
        self.auth(self.customer_a)
        response = self.post_message(
            self.inquiry, "sneaky", message_type=MessageType.INTERNAL
        )
        self.assertEqual(response.status_code, 400, response.content)

    def test_customer_cannot_post_an_agent_reply(self):
        self.auth(self.customer_a)
        response = self.post_message(
            self.inquiry, "I am staff", message_type=MessageType.AGENT_REPLY
        )
        self.assertEqual(response.status_code, 400, response.content)

    def test_agent_can_post_a_reply_and_an_internal_note(self):
        self.auth(self.agent)
        reply = self.post_message(self.inquiry, "Working on it")
        self.assertEqual(reply.status_code, 201, reply.content)
        self.assertEqual(reply.json()["message_type"], MessageType.AGENT_REPLY)

        internal = self.post_message(
            self.inquiry, "Internal escalation", is_internal=True
        )
        self.assertEqual(internal.status_code, 201, internal.content)
        self.assertEqual(internal.json()["message_type"], MessageType.INTERNAL)
        self.assertTrue(internal.json()["is_internal"])

    def test_customer_never_sees_internal_notes_in_the_listing(self):
        self.auth(self.agent)
        self.post_message(self.inquiry, "Customer-visible reply")
        self.post_message(self.inquiry, "Hidden internal note", is_internal=True)

        self.auth(self.customer_a)
        response = self.client.get(self.messages_url(self.inquiry))
        self.assertEqual(response.status_code, 200, response.content)
        results = response.json()["results"]
        contents = [item["content"] for item in results]
        self.assertIn("Customer-visible reply", contents)
        self.assertNotIn("Hidden internal note", contents)
        self.assertTrue(
            all(item["message_type"] != MessageType.INTERNAL for item in results)
        )

    def test_agent_sees_the_full_conversation(self):
        self.auth(self.agent)
        self.post_message(self.inquiry, "reply")
        self.post_message(self.inquiry, "internal", is_internal=True)

        response = self.client.get(self.messages_url(self.inquiry))
        self.assertEqual(response.status_code, 200, response.content)
        results = response.json()["results"]
        self.assertEqual(len(results), 2)
        self.assertTrue(any(item["is_internal"] for item in results))

    def test_conversation_is_ordered_by_timestamp(self):
        self.auth(self.agent)
        self.post_message(self.inquiry, "first")
        self.post_message(self.inquiry, "second")
        self.post_message(self.inquiry, "third")

        response = self.client.get(self.messages_url(self.inquiry))
        contents = [item["content"] for item in response.json()["results"]]
        self.assertEqual(contents, ["first", "second", "third"])


class MessageApiAuthorizationTests(CommunicationTestCase):
    def test_cross_customer_access_returns_404(self):
        self.auth(self.customer_b)
        response = self.client.get(self.messages_url(self.inquiry))
        self.assertEqual(response.status_code, 404, response.content)

    def test_foreign_tenant_access_returns_404(self):
        self.auth(self.globex_agent)
        response = self.client.get(self.messages_url(self.inquiry))
        # The inquiry lives in acme; globex's agent resolves to the globex
        # tenant, so the acme inquiry is invisible (404, never a 403 leak).
        self.assertEqual(response.status_code, 404, response.content)

    def test_unauthenticated_access_is_rejected(self):
        response = self.client.get(self.messages_url(self.inquiry))
        self.assertIn(response.status_code, (401, 403))

    def test_user_without_membership_is_rejected(self):
        outsider = self.make_user("nobody@nowhere.test")
        self.auth(outsider)
        response = self.client.get(self.messages_url(self.inquiry))
        self.assertEqual(response.status_code, 403, response.content)


# ---------------------------------------------------------------------------
# Integration — read / unread tracking
# ---------------------------------------------------------------------------
class ReadStatusApiTests(CommunicationTestCase):
    def test_mark_read_clears_the_unread_count(self):
        self.auth(self.agent)
        self.post_message(self.inquiry, "reply one")
        self.post_message(self.inquiry, "reply two")

        self.auth(self.customer_a)
        before = self.client.get(self.messages_url(self.inquiry)).json()["results"]
        self.assertTrue(all(item["is_read"] is False for item in before))

        response = self.client.post(self.read_url(self.inquiry))
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["marked_read"], 2)
        self.assertEqual(body["unread_count"], 0)

        after = self.client.get(self.messages_url(self.inquiry)).json()["results"]
        self.assertTrue(all(item["is_read"] is True for item in after))

    def test_marking_read_does_not_cover_internal_notes(self):
        self.auth(self.agent)
        self.post_message(self.inquiry, "reply")
        self.post_message(self.inquiry, "secret", is_internal=True)

        self.auth(self.customer_a)
        response = self.client.post(self.read_url(self.inquiry))
        self.assertEqual(response.status_code, 200, response.content)
        # Only the single customer-visible message could be marked read.
        self.assertEqual(response.json()["marked_read"], 1)


# ---------------------------------------------------------------------------
# Integration — attachments (upload validation & access authorization)
# ---------------------------------------------------------------------------
class AttachmentApiTests(CommunicationTestCase):
    def setUp(self):
        super().setUp()
        self._media = tempfile.mkdtemp(prefix="ims-media-")
        self.addCleanup(shutil.rmtree, self._media, ignore_errors=True)
        self._override = override_settings(MEDIA_ROOT=self._media)
        self._override.enable()
        self.addCleanup(self._override.disable)

    def _make_message(self, actor, **extra):
        set_current_tenant(self.acme)
        return services.post_message(
            inquiry=self.inquiry, sender=actor, content="see attachment", **extra
        )

    def test_customer_can_upload_a_valid_attachment(self):
        message = self._make_message(self.customer_a)
        self.auth(self.customer_a)
        response = self.client.post(
            self.attachments_url(self.inquiry),
            {"message": str(message.id), "file": _png()},
            format="multipart",
        )
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        self.assertEqual(body["original_filename"], "receipt.png")
        self.assertEqual(body["content_type"], "image/png")
        self.assertIn("/attachments/", body["download_url"])

        attachment = InquiryAttachment.all_objects.get(id=body["id"])
        # Safe storage: the client filename is not part of the stored path.
        self.assertNotIn("receipt", attachment.file.name)
        self.assertTrue(attachment.file.name.endswith(".png"))

    def test_upload_rejects_a_disallowed_extension(self):
        message = self._make_message(self.customer_a)
        self.auth(self.customer_a)
        upload = SimpleUploadedFile(
            "evil.exe", b"MZ", content_type="application/octet-stream"
        )
        response = self.client.post(
            self.attachments_url(self.inquiry),
            {"message": str(message.id), "file": upload},
            format="multipart",
        )
        self.assertEqual(response.status_code, 400, response.content)

    def test_upload_rejects_an_oversized_file(self):
        message = self._make_message(self.customer_a)
        self.auth(self.customer_a)
        upload = SimpleUploadedFile(
            "big.png",
            b"0" * (MAX_ATTACHMENT_SIZE + 1),
            content_type="image/png",
        )
        response = self.client.post(
            self.attachments_url(self.inquiry),
            {"message": str(message.id), "file": upload},
            format="multipart",
        )
        self.assertEqual(response.status_code, 400, response.content)

    def test_customer_cannot_attach_to_an_internal_message(self):
        internal = self._make_message(self.agent, is_internal=True)
        self.auth(self.customer_a)
        response = self.client.post(
            self.attachments_url(self.inquiry),
            {"message": str(internal.id), "file": _png()},
            format="multipart",
        )
        self.assertEqual(response.status_code, 400, response.content)

    def test_download_of_an_internal_attachment_is_hidden_from_customers(self):
        internal = self._make_message(self.agent, is_internal=True)
        set_current_tenant(self.acme)
        attachment = services.create_attachment(
            message=internal, uploaded_file=_png(), uploader=self.agent
        )

        self.auth(self.customer_a)
        response = self.client.get(
            self.download_url(self.inquiry, attachment)
        )
        self.assertEqual(response.status_code, 404, response.content)

    def test_agent_can_download_an_attachment(self):
        message = self._make_message(self.agent)
        set_current_tenant(self.acme)
        attachment = services.create_attachment(
            message=message, uploaded_file=_png(), uploader=self.agent
        )
        self.auth(self.agent)
        response = self.client.get(
            self.download_url(self.inquiry, attachment)
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response["Content-Disposition"])
        # Streaming the body proves the bytes are reachable to the agent.
        body = b"".join(response.streaming_content)
        self.assertTrue(body)

    def test_attachment_of_a_visible_message_is_listed_with_the_message(self):
        message = self._make_message(self.agent)
        set_current_tenant(self.acme)
        services.create_attachment(
            message=message, uploaded_file=_png(), uploader=self.agent
        )
        self.auth(self.customer_a)
        results = self.client.get(self.messages_url(self.inquiry)).json()["results"]
        self.assertEqual(len(results), 1)
        attachments = results[0]["attachments"]
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0]["original_filename"], "receipt.png")
