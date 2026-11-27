"""SMTP email sender for OTP delivery (supports Gmail App Password STARTTLS/SSL)."""

from email.message import EmailMessage
import logging
import smtplib
import ssl

from knn.core.config import settings

logger = logging.getLogger(__name__)

_PURPOSE_SUBJECTS = {
    "verify_email": "[Knowledge Orbit] Mã OTP xác minh tài khoản",
    "reset_password": "[Knowledge Orbit] Mã OTP đặt lại mật khẩu",
    "change_password": "[Knowledge Orbit] Mã OTP xác nhận đổi mật khẩu",
}


def send_otp_email(to_email: str, code: str, purpose: str) -> bool:
    """Send an OTP email via SMTP when configured; skips synthetic .local test addresses."""
    if not settings.smtp_enabled:
        return False
    recipient = (to_email or "").strip()
    if not recipient or recipient.lower().endswith(".local"):
        return False

    subject = _PURPOSE_SUBJECTS.get(purpose, "[Knowledge Orbit] Mã xác thực OTP")
    ttl = settings.otp_ttl_minutes
    plain_body = (
        f"Xin chào,\n\n"
        f"Mã OTP của bạn là: {code}\n"
        f"Mã có hiệu lực trong {ttl} phút. Tuyệt đối không chia sẻ mã này cho người khác.\n\n"
        f"— Knowledge Neural Network (Knowledge Orbit)"
    )
    html_body = (
        "<div style='font-family:Segoe UI,Arial,sans-serif;max-width:480px;margin:0 auto;padding:20px;"
        "background:#0f172a;color:#e2e8f0;border-radius:12px'>"
        "<h2 style='margin:0 0 12px;color:#93c5fd'>Knowledge Orbit</h2>"
        "<p style='margin:0 0 16px'>Mã xác thực OTP của bạn là:</p>"
        f"<div style='font-size:28px;font-weight:700;letter-spacing:6px;padding:14px 18px;"
        f"background:#1e293b;border-radius:8px;text-align:center;color:#f8fafc'>{code}</div>"
        f"<p style='margin:16px 0 0;font-size:13px;color:#94a3b8'>Mã có hiệu lực trong {ttl} phút. "
        "Nếu bạn không yêu cầu mã này, hãy bỏ qua email này.</p>"
        "</div>"
    )

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.smtp_from or settings.smtp_user
    msg["To"] = recipient
    msg.set_content(plain_body)
    msg.add_alternative(html_body, subtype="html")

    try:
        context = ssl.create_default_context()
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10, context=context) as server:
                server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
                server.ehlo()
                if settings.smtp_use_tls:
                    server.starttls(context=context)
                    server.ehlo()
                server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(msg)
        logger.info("Sent OTP email purpose=%s to=%s", purpose, recipient)
        return True
    except Exception as exc:
        # Never log OTP code or SMTP credentials.
        logger.error("SMTP delivery failed purpose=%s to=%s err=%s", purpose, recipient, exc)
        return False
