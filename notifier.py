#!/usr/bin/python3
#
# notifier.py
# -----------
# Contact / notification module for the MaxPatrol 10 VM (PT VM) integration
# Sends e-mail messages with optional report attachments.
#
# Everything (server, credentials, security toggles, recipients) is read from
# .env through config.mail, so call sites only supply the message body and any
# attachments:
#
#     from notifier import notify
#     notify(body="Scan finished", attachments=["/path/report.pdf"])
#
# Protocol selection (MAIL_PROTOCOL in .env):
#   * smtp  - send mail                         (implemented)
#   * imap  - inbound / append-to-Sent client   (reserved, not yet implemented)
#
# Security toggles (.env):
#   SMTP_USE_SSL     - implicit TLS on connect (SMTP over SSL, usually port 465)
#   SMTP_USE_TLS     - opportunistic STARTTLS upgrade (usually port 587)
#   SMTP_VERIFY_CERT - when false, the server certificate is NOT validated, so
#                      self-signed / hostname-mismatched certs are accepted.
#                      Convenient for lab gateways; avoid in production.

import os
import ssl
import smtplib
import mimetypes
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from config import mail
import log_file


def _log(text, level="INFO"):
    """Mirror project logging: tagged line to stdout and to log_file."""
    line = f"[{level}] {text}"
    print(line)
    try:
        prefix = "error" if level == "ERROR" else "log"
        log_file.write(text=f"{line} {datetime.now()}", prefix=prefix)
    except Exception:
        # Logging must never break the actual notification.
        pass


class Notifier:
    """SMTP e-mail sender driven by config.mail (.env)."""

    def __init__(self, cfg=mail):
        self.cfg = cfg

    # --- helpers --------------------------------------------------------
    @staticmethod
    def _as_addr_list(value):
        """Accept a list or comma-separated string; return a clean address list."""
        if value is None:
            return []
        if isinstance(value, str):
            return [a.strip() for a in value.split(",") if a.strip()]
        return [str(a).strip() for a in value if str(a).strip()]

    def _build_context(self):
        """Build the SSL/TLS context, honouring SMTP_VERIFY_CERT."""
        context = ssl.create_default_context()
        if not self.cfg.VERIFY_CERT:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            _log("TLS certificate verification DISABLED (SMTP_VERIFY_CERT=false)", "WARN")
        return context

    @staticmethod
    def _attach(msg, path):
        """Attach a single file; skip (with a warning) if it is missing."""
        if not os.path.isfile(path):
            _log(f"Attachment not found, skipping: {path}", "WARN")
            return
        ctype, encoding = mimetypes.guess_type(path)
        if ctype is None or encoding is not None:
            ctype = "application/octet-stream"
        maintype, subtype = ctype.split("/", 1)
        with open(path, "rb") as fh:
            data = fh.read()
        msg.add_attachment(data, maintype=maintype, subtype=subtype,
                           filename=os.path.basename(path))
        _log(f"Attached {os.path.basename(path)} ({len(data)} bytes)")

    def _build_message(self, subject, body, attachments, to_list, cc_list, html):
        """Assemble the EmailMessage (headers, body, attachments)."""
        from_addr = self.cfg.MAIL_FROM
        if not from_addr:
            raise ValueError("MAIL_FROM / SMTP_LOGIN is not configured in .env")

        msg = EmailMessage()
        msg["From"] = (formataddr((self.cfg.MAIL_FROM_NAME, from_addr))
                       if self.cfg.MAIL_FROM_NAME else from_addr)
        msg["To"] = ", ".join(to_list)
        if cc_list:
            msg["Cc"] = ", ".join(cc_list)
        subject = self.cfg.DEFAULT_SUBJECT if subject is None else subject
        msg["Subject"] = f"{self.cfg.SUBJECT_PREFIX}{subject}"
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid()

        if html:
            msg.set_content("This message requires an HTML-capable mail client.")
            msg.add_alternative(body, subtype="html")
        else:
            msg.set_content(body)

        for path in (attachments or []):
            self._attach(msg, path)
        return msg

    # --- public API -----------------------------------------------------
    def send(self, body="", subject=None, attachments=None,
             to=None, cc=None, bcc=None, html=False):
        """
        Send one e-mail. Recipients/subject default to .env when not given.

        Returns True on success and raises on failure (so the integration can
        decide whether a failed notification is fatal).
        """
        if self.cfg.PROTOCOL != "smtp":
            raise NotImplementedError(
                f"MAIL_PROTOCOL '{self.cfg.PROTOCOL}' is not supported yet; "
                f"only 'smtp' is implemented")
        if not self.cfg.SMTP_HOST:
            raise ValueError("SMTP_HOST is not configured in .env")

        to_list = self._as_addr_list(self.cfg.MAIL_TO if to is None else to)
        cc_list = self._as_addr_list(self.cfg.MAIL_CC if cc is None else cc)
        bcc_list = self._as_addr_list(self.cfg.MAIL_BCC if bcc is None else bcc)
        rcpts = to_list + cc_list + bcc_list
        if not rcpts:
            raise ValueError("No recipients (set MAIL_TO in .env or pass to=...)")

        msg = self._build_message(subject, body, attachments, to_list, cc_list, html)

        use_ssl = self.cfg.USE_SSL
        use_tls = self.cfg.USE_TLS and not use_ssl  # SSL and STARTTLS are mutually exclusive
        context = self._build_context() if (use_ssl or use_tls) else None

        _log(f"Connecting to SMTP {self.cfg.SMTP_HOST}:{self.cfg.SMTP_PORT} "
             f"(ssl={use_ssl}, starttls={use_tls}, verify_cert={self.cfg.VERIFY_CERT})")

        try:
            if use_ssl:
                server = smtplib.SMTP_SSL(self.cfg.SMTP_HOST, self.cfg.SMTP_PORT,
                                          timeout=self.cfg.TIMEOUT, context=context)
            else:
                server = smtplib.SMTP(self.cfg.SMTP_HOST, self.cfg.SMTP_PORT,
                                      timeout=self.cfg.TIMEOUT)
            with server:
                server.ehlo()
                if use_tls:
                    server.starttls(context=context)
                    server.ehlo()
                if self.cfg.SMTP_LOGIN:
                    server.login(self.cfg.SMTP_LOGIN, str(self.cfg.SMTP_PASSWORD or ""))
                server.send_message(msg, from_addr=self.cfg.MAIL_FROM, to_addrs=rcpts)
            _log(f"Sent '{msg['Subject']}' to {len(rcpts)} recipient(s)")
            return True
        except Exception as exc:
            # Never log the password; just the failure reason.
            _log(f"Failed to send mail: {exc}", "ERROR")
            raise


# --- module-level convenience ------------------------------------------
_default_notifier = None


def notify(body="", subject=None, attachments=None, **kwargs):
    """Send using the default .env-configured Notifier"""
    global _default_notifier
    if _default_notifier is None:
        _default_notifier = Notifier()
    return _default_notifier.send(body=body, subject=subject,
                                  attachments=attachments, **kwargs)


def safe_notify(body="", subject=None, attachments=None, **kwargs):
    """
    Best-effort notification for jobs that must never fail on a mail error
    (cron-style maintenance tasks). Returns True if sent, False otherwise -
    it logs and swallows any exception instead of propagating it.

    Honours the NOTIFIER_SUPPRESS environment variable: when it is truthy the
    message is skipped entirely (useful for muting status mail during testing
    or maintenance without editing .env). Report deliveries that must always
    go out should call notify() directly rather than safe_notify().

    No need to set it in .env you can just set an environment variable.
    """
    if str(os.getenv("NOTIFIER_SUPPRESS", "")).strip().lower() in (
            "1", "true", "yes", "on", "y", "t"):
        _log("Notification suppressed (NOTIFIER_SUPPRESS set)")
        return False
    try:
        return bool(notify(body=body, subject=subject, attachments=attachments, **kwargs))
    except Exception as exc:
        _log(f"Notification skipped (mail error): {exc}", "WARN")
        return False


if __name__ == "__main__":
    # Manual smoke test: sends a message using the current .env settings.
    notify(
        subject="Maxpatrol VM Integrations - notifier.py self-test",
        body=f"Test message from the PT VM notifier at {datetime.now()}.",
    )
