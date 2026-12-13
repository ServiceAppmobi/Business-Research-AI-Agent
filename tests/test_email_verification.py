import pytest

from app import email, email_verification as ev
from app.config import settings


class FakeSMTP:
    """Scripted SMTP probe double: rcpt replies keyed by recipient."""

    replies = {}

    def __init__(self, host, port, timeout=None):
        self.host = host

    def ehlo(self, helo):
        return 250, b"ok"

    def mail(self, sender):
        return 250, b"ok"

    def rcpt(self, recipient):
        for needle, reply in self.replies.items():
            if needle in recipient:
                return reply
        return 250, b"ok"

    def rset(self):
        return 250, b"ok"

    def quit(self):
        return 221, b"bye"

    def close(self):
        pass


@pytest.fixture(autouse=True)
def clear_caches():
    ev._MX_CACHE.clear()
    ev._PROBE_CACHE.clear()
    ev._CATCH_ALL_CACHE.clear()
    FakeSMTP.replies = {}
    yield


def test_syntax_and_personal_addresses():
    assert ev.syntax_ok("jan.kowalski@gmail.com")
    assert ev.is_personal("jan.kowalski@gmail.com")
    assert not ev.syntax_ok("not-an-email")
    assert not ev.syntax_ok("a@b")
    assert not ev.syntax_ok("a..b@example.com")


def test_no_mx_is_rejected(monkeypatch):
    monkeypatch.setattr(ev, "mx_hosts", lambda domain: [])
    result = ev.verify_email("buyer@no-mx.example.org")
    assert result["sendable"] is False
    assert result["reason"] == "no_mx"


def test_mx_lookup_failure_unverified(monkeypatch):
    monkeypatch.setattr(ev, "mx_hosts", lambda domain: None)
    # Cold outreach: skip and retry later.
    assert ev.verify_email("buyer@example.org")["sendable"] is False
    # Transactional mail to a paying customer: do not block delivery.
    result = ev.verify_email("buyer@example.org", allow_unverified_mx=True)
    assert result["sendable"] is True
    assert result["status"] == "unverified"


def test_blocked_smtp_probe_is_unverified_not_rejected(monkeypatch):
    monkeypatch.setattr(ev, "mx_hosts", lambda domain: ["mx.example.org"])

    def blocked(host, port, timeout=None):
        raise OSError("port 25 blocked")

    result = ev.verify_email("buyer@example.org", smtp_factory=blocked)
    assert result["sendable"] is True
    assert result["status"] == "unverified"


def test_user_unknown_and_mailbox_full_rejected(monkeypatch):
    monkeypatch.setattr(ev, "mx_hosts", lambda domain: ["mx.example.org"])
    FakeSMTP.replies = {"ghost": (550, b"5.1.1 User unknown")}
    result = ev.verify_email("ghost@example.org", smtp_factory=FakeSMTP)
    assert result["sendable"] is False
    assert result["reason"] == "user_unknown"

    ev._PROBE_CACHE.clear()
    FakeSMTP.replies = {"full": (552, b"Mailbox full")}
    result = ev.verify_email("full@example.org", smtp_factory=FakeSMTP)
    assert result["sendable"] is False
    assert result["reason"] == "mailbox_full"


def test_catch_all_and_role_lower_confidence(monkeypatch):
    monkeypatch.setattr(ev, "mx_hosts", lambda domain: ["mx.example.org"])
    # FakeSMTP accepts every RCPT, including the random catch-all probe.
    result = ev.verify_email("info@firma.example.org", smtp_factory=FakeSMTP)
    assert result["sendable"] is True
    assert result["status"] == "catch_all"
    assert result["role"] is True
    assert result["confidence"] <= 0.65


def test_personal_address_never_rejected_for_being_personal(monkeypatch):
    monkeypatch.setattr(ev, "mx_hosts", lambda domain: ["mx.gmail.com"])
    FakeSMTP.replies = {"serviceapp-verify": (550, b"User unknown")}
    result = ev.verify_email("jan.kowalski@gmail.com", smtp_factory=FakeSMTP)
    assert result["sendable"] is True
    assert result["personal"] is True


def test_classify_bounce():
    assert ev.classify_bounce("complained", None) == "permanent"
    assert ev.classify_bounce("suppressed", None) == "permanent"
    assert ev.classify_bounce("bounced", {"type": "permanent"}) == "permanent"
    assert ev.classify_bounce(
        "bounced", {"type": "transient", "subType": "MailboxFull"}) == "permanent"
    assert ev.classify_bounce(
        "bounced", {"type": "transient", "message": "try again later"}) == "soft"
    assert ev.classify_bounce("delivered", None) is None


def test_suppression_store_sqlite(tmp_path):
    store = ev.SqliteSuppressionStore(tmp_path / "db.sqlite3")
    assert store.check("buyer@example.org") == (False, "")
    store.record_permanent("buyer@example.org", "hard_bounce")
    blocked, reason = store.check("buyer@example.org")
    assert blocked and "hard_bounce" in reason
    # Soft bounces pause, then suppress permanently at the attempt limit.
    assert store.record_soft("soft@example.org", "soft_bounce") == "soft"
    assert store.check("soft@example.org")[0] is True
    store.record_soft("soft@example.org", "soft_bounce")
    assert store.record_soft("soft@example.org", "soft_bounce") == "permanent"
    store.record_attempt(sent=True)
    store.record_attempt(bounced=True)
    stats = store.stats()
    assert stats["attempted"] == 2
    assert stats["bounce_rate"] == 0.5


def test_send_skips_suppressed_and_invalid(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "resend_api_key", "test-key")
    monkeypatch.setattr(settings, "email_from", "Reports <reports@example.com>")
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "db.sqlite3"))
    sent = []
    monkeypatch.setattr(email.requests, "post",
                        lambda *a, **k: sent.append(k) or type(
                            "R", (), {"raise_for_status": lambda self: None})())

    # Invalid syntax: skipped, suppressed, nothing sent.
    assert email.send_report_ready_email("not-an-email", "order-1") is False
    assert sent == []
    # Hard bounce event suppresses forever.
    email.record_resend_event("buyer@example.org", "bounced",
                              {"type": "permanent", "subType": "NoEmail"})
    monkeypatch.setattr(ev, "verify_email", lambda *a, **k: {
        "sendable": True, "reason": "ok", "status": "valid",
        "confidence": 0.95, "role": False, "personal": False,
        "catch_all": False, "smtp_code": 250, "detail": ""})
    assert email.send_report_ready_email("buyer@example.org", "order-2") is False
    assert sent == []
    stats = email.email_delivery_stats()
    assert stats["skipped"] == 2
    assert stats["bounced"] == 1
    assert stats["bounce_rate"] > 0
