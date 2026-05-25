from __future__ import annotations

import base64
import json
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Any

from app.config import EmailConfig


@dataclass(frozen=True)
class PreparedEmail:
    to_email: str
    from_email: str
    from_name: str
    subject: str
    body: str
    provider: str = "smtp"


@dataclass(frozen=True)
class EmailSendResult:
    status: str
    provider_message_id: str | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "sent"


class DepartmentEmailGateway:
    def __init__(self, cfg: EmailConfig | None = None) -> None:
        self.cfg = cfg or EmailConfig()

    def dept_email_map(self) -> dict[str, str]:
        raw = self.cfg.dept_email_map or "{}"
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        if not isinstance(parsed, dict):
            return {}
        return {str(k): str(v) for k, v in parsed.items() if v}

    def resolve_recipient(self, dept_id: str | None, department_email: str | None = None) -> str | None:
        if department_email:
            return department_email
        if dept_id:
            mapped = self.dept_email_map().get(str(dept_id))
            if mapped:
                return mapped
        return self.cfg.dept_email_default

    def is_configured(self) -> bool:
        if not self.cfg.delivery_enabled:
            return False
        if self.cfg.delivery_mode != "smtp":
            return False
        if not self.cfg.smtp_host or not self.cfg.smtp_from_email:
            return False
        if self.cfg.smtp_oauth_token:
            return bool(self.cfg.smtp_username)
        return bool(self.cfg.smtp_username and self.cfg.smtp_password)

    def config_error(self) -> str | None:
        if not self.cfg.delivery_enabled:
            return "Email delivery is disabled. Set EMAIL_DELIVERY_ENABLED=true."
        if self.cfg.delivery_mode != "smtp":
            return f"Unsupported email delivery mode: {self.cfg.delivery_mode}"
        if not self.cfg.smtp_host:
            return "SMTP_HOST is not set."
        if not self.cfg.smtp_from_email:
            return "SMTP_FROM_EMAIL is not set."
        if self.cfg.smtp_oauth_token and not self.cfg.smtp_username:
            return "SMTP_USERNAME is required for SMTP_OAUTH_TOKEN."
        if not self.cfg.smtp_oauth_token and not (self.cfg.smtp_username and self.cfg.smtp_password):
            return "SMTP_USERNAME and SMTP_PASSWORD, or SMTP_OAUTH_TOKEN, are required."
        return None

    def prepare_escalation_email(
            self,
            *,
            ticket_id: str,
            dept_id: str | None,
            department_email: str | None = None,
            status: str,
            summary: str | None,
            history: list[dict[str, Any]],
            draft_reply: str | None = None,
            body_prefix: str | None = None,
    ) -> PreparedEmail | None:
        to_email = self.resolve_recipient(dept_id, department_email)
        if not to_email:
            return None

        subject = f"[{dept_id or 'NO-DEPT'}][ticket:{ticket_id}] Escalated support ticket"
        lines: list[str] = []
        if body_prefix:
            lines.extend([body_prefix.strip(), ""])

        lines.extend([
            f"ticket_id: {ticket_id}",
            f"status: {status}",
            f"department: {dept_id or '-'}",
            "",
            "summary:",
            summary or "-",
            "",
            "conversation:",
        ])

        if history:
            for item in history:
                created_at = item.get("created_at") or ""
                author_type = item.get("author_type") or "unknown"
                content = (item.get("content") or "").strip()
                lines.append(f"[{created_at}] {author_type}: {content}")
        else:
            lines.append("-")

        if draft_reply:
            lines.extend(["", "draft_reply:", draft_reply])

        return PreparedEmail(
            to_email=to_email,
            from_email=self.cfg.smtp_from_email,
            from_name=self.cfg.smtp_from_name,
            subject=subject,
            body="\n".join(lines),
            provider="smtp",
        )

    def send(self, email: PreparedEmail) -> EmailSendResult:
        config_error = self.config_error()
        if config_error:
            return EmailSendResult(status="skipped", error=config_error)

        msg = EmailMessage()
        message_id = make_msgid(domain=(self.cfg.smtp_from_email.split("@")[-1] or None))
        msg["From"] = formataddr((email.from_name, email.from_email))
        msg["To"] = email.to_email
        msg["Subject"] = email.subject
        msg["Message-ID"] = message_id
        msg.set_content(email.body)

        try:
            if self.cfg.smtp_use_ssl:
                context = ssl.create_default_context()
                with smtplib.SMTP_SSL(
                        self.cfg.smtp_host,
                        self.cfg.smtp_port,
                        timeout=self.cfg.smtp_timeout_seconds,
                        context=context,
                ) as server:
                    self._authenticate(server)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(
                        self.cfg.smtp_host,
                        self.cfg.smtp_port,
                        timeout=self.cfg.smtp_timeout_seconds,
                ) as server:
                    server.ehlo()
                    if self.cfg.smtp_use_starttls:
                        server.starttls(context=ssl.create_default_context())
                        server.ehlo()
                    self._authenticate(server)
                    server.send_message(msg)
        except Exception as exc:
            return EmailSendResult(status="failed", error=str(exc))

        return EmailSendResult(status="sent", provider_message_id=message_id)

    def _authenticate(self, server: smtplib.SMTP) -> None:
        if self.cfg.smtp_oauth_token:
            auth_string = f"user={self.cfg.smtp_username}\x01auth=Bearer {self.cfg.smtp_oauth_token}\x01\x01"
            auth_b64 = base64.b64encode(auth_string.encode("utf-8")).decode("ascii")
            code, response = server.docmd("AUTH", "XOAUTH2 " + auth_b64)
            if code != 235:
                raise smtplib.SMTPAuthenticationError(code, response)
            return

        if self.cfg.smtp_username and self.cfg.smtp_password:
            server.login(self.cfg.smtp_username, self.cfg.smtp_password)
