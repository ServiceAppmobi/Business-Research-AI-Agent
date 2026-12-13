import base64
import logging
from html import escape
from urllib.parse import urljoin

import requests

from app import email_verification
from app.config import settings
from app.email_verification import SqliteSuppressionStore, pre_send_check

logger = logging.getLogger(__name__)
RESEND_API_URL = "https://api.resend.com/emails"


def email_is_configured() -> bool:
    return bool(settings.resend_api_key and settings.email_from)


def _store() -> SqliteSuppressionStore:
    return SqliteSuppressionStore(settings.database_path)


def email_delivery_stats() -> dict:
    """Attempted/sent/bounced/skipped counters and bounce_rate."""
    return _store().stats()


def record_resend_event(to: str, event: str, bounce: dict | None = None):
    """Record a Resend delivery event (bounced/complained/suppressed).

    Permanent events suppress the address forever; soft bounces pause
    it and suppress after the attempt budget. Call this from a Resend
    webhook handler / event sync so bounces feed the suppression list.
    """
    kind = _store().record_event(to, event, bounce)
    logger.info("Resend event %s for %s classified as %s; stats=%s",
                event, to, kind, email_delivery_stats())
    return kind


def _send_email(to: str, subject: str, html: str, attachments: list[dict] | None = None) -> bool:
    if not settings.resend_api_key or not settings.email_from:
        logger.info("Email delivery skipped: Resend is not configured")
        return False
    store = _store()
    # Transactional mail to a paying customer: a DNS-over-HTTPS outage
    # (mx_unverified) or a blocked SMTP probe (unverified) must not
    # block delivery; only definitive evidence (invalid syntax, no MX,
    # user unknown, mailbox full, suppression list) skips the send.
    sendable, reason, _verification = pre_send_check(
        to, store, allow_unverified_mx=True,
        log=lambda message: logger.warning(message))
    if not sendable:
        logger.warning("Email delivery skipped for %s: %s; stats=%s",
                       to, reason, store.stats())
        return False
    payload = {"from": settings.email_from, "to": [to], "subject": subject, "html": html}
    if attachments:
        payload["attachments"] = attachments
    try:
        response = requests.post(
            RESEND_API_URL,
            headers={"Authorization": f"Bearer {settings.resend_api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=12,
        )
        response.raise_for_status()
        store.record_attempt(sent=True)
        logger.info("Email accepted by Resend for %s; stats=%s", to, store.stats())
        return True
    except requests.RequestException as exc:
        # A synchronous Resend rejection naming suppression/invalid
        # recipient is definitive: never try that address again.
        body = ""
        if exc.response is not None:
            try:
                body = exc.response.text or ""
            except Exception:
                body = ""
        lowered = body.lower()
        if "suppress" in lowered:
            store.record_permanent(to, "suppressed")
            store.record_attempt(bounced=True)
        elif any(hint in lowered for hint in
                 email_verification._USER_UNKNOWN_HINTS +
                 email_verification._MAILBOX_FULL_HINTS):
            store.record_permanent(to, "hard_bounce")
            store.record_attempt(bounced=True)
        else:
            store.record_attempt()
        logger.exception("Email delivery failed for %s; stats=%s", to, store.stats())
        return False
def send_order_access_email(to: str, order_id: str, access_token: str) -> bool:
    portal_url = urljoin(settings.app_base_url.rstrip("/") + "/", "portal")
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:620px;margin:auto;color:#10243d">
      <h2>Your Business Research order access</h2>
      <p>Keep these private access details safe. They let you view your order and report.</p>
      <p><strong>Order reference</strong><br>{escape(order_id)}</p>
      <p><strong>Secure access token</strong><br><code>{escape(access_token)}</code></p>
      <p><a href="{escape(portal_url, quote=True)}">Open your secure customer portal</a></p>
      <p style="color:#64748b;font-size:12px">Do not forward this email. Anyone with the access token can view your order and report.</p>
    </div>"""
    return _send_email(to, "Your Business Research order access", html)


def send_report_ready_email(to: str, order_id: str, report_pdf: bytes | None = None) -> bool:
    portal_url = urljoin(settings.app_base_url.rstrip("/") + "/", "portal")
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:620px;margin:auto;color:#10243d">
      <h2>Your business research report is ready</h2>
      <p>Your report for order <strong>{escape(order_id)}</strong> has been generated.</p>
      <p>The PDF report is attached to this email. You can also open the secure customer portal to review or download it.</p>
      <p><a href="{escape(portal_url, quote=True)}">Open customer portal</a></p>
      <p style="color:#64748b;font-size:12px">Keep your order access token private. The portal requires your order reference and token.</p>
    </div>"""
    attachments = None
    if report_pdf:
        attachments = [{
            "filename": f"business-research-{order_id}.pdf",
            "content": base64.b64encode(report_pdf).decode("ascii"),
        }]
    return _send_email(
        to,
        "Your Business Research report is ready",
        html,
        attachments=attachments,
    )
