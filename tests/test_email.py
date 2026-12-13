import base64

import pytest

from app import email, email_verification
from app.config import settings


@pytest.fixture(autouse=True)
def stub_verification(monkeypatch, tmp_path):
    # buyer@example.com has a null MX; stub verification + use a temp
    # suppression DB so these tests exercise the Resend payload only.
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "db.sqlite3"))
    monkeypatch.setattr(email_verification, "verify_email", lambda *a, **k: {
        "sendable": True, "reason": "ok", "status": "valid",
        "confidence": 0.95, "role": False, "personal": False,
        "catch_all": False, "smtp_code": 250, "detail": ""})


class FakeResponse:
    def raise_for_status(self):
        return None


def test_access_email_uses_resend_and_keeps_token_out_of_url(monkeypatch):
    monkeypatch.setattr(settings, "resend_api_key", "test-resend-key")
    monkeypatch.setattr(settings, "email_from", "Reports <reports@example.com>")
    monkeypatch.setattr(settings, "app_base_url", "https://research.example.com")
    captured = {}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(email.requests, "post", fake_post)
    assert email.send_order_access_email("buyer@example.com", "order-123", "secret-token")
    assert captured["url"] == email.RESEND_API_URL
    assert captured["json"]["to"] == ["buyer@example.com"]
    assert "secret-token" in captured["json"]["html"]
    assert "secret-token" not in captured["json"]["html"].split('href="')[1].split('"')[0]


def test_report_ready_email_attaches_generated_pdf(monkeypatch):
    monkeypatch.setattr(settings, "resend_api_key", "test-resend-key")
    monkeypatch.setattr(settings, "email_from", "Business Research AI <reports@serviceapp.mobi>")
    monkeypatch.setattr(settings, "app_base_url", "https://business-research.example.com")
    captured = {}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return FakeResponse()

    pdf_bytes = b"%PDF-1.4 test report"
    monkeypatch.setattr(email.requests, "post", fake_post)

    assert email.send_report_ready_email("buyer@example.com", "order-123", pdf_bytes)
    payload = captured["json"]
    assert captured["url"] == email.RESEND_API_URL
    assert payload["to"] == ["buyer@example.com"]
    assert "attached to this email" in payload["html"]
    assert payload["attachments"] == [{
        "filename": "business-research-order-123.pdf",
        "content": base64.b64encode(pdf_bytes).decode("ascii"),
    }]


def test_email_is_skipped_when_not_configured(monkeypatch):
    monkeypatch.setattr(settings, "resend_api_key", "")
    monkeypatch.setattr(settings, "email_from", "")
    assert email.send_report_ready_email("buyer@example.com", "order-123") is False
