"""Alert emails to Lei only (email.alert_to), never to the user (proposal 4, 6, 8 M4)."""
from __future__ import annotations

import smtplib
import socket
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from . import mailer
from .run import RunResult


def needs_alert(result: RunResult | None, error: str | None) -> bool:
    return bool(error) or (result is not None and (bool(result.alerts) or result.status == "abnormal"
                                                   or result.send_failed))


def compose(cfg: dict, result: RunResult | None, error: str | None, local_date: str) -> EmailMessage:
    lines, problems = [], []
    if error:
        problems.append("run crashed")
    if result is not None:
        if result.status == "abnormal":
            problems.append("abnormal run: no email to the user, nothing written")
        if result.send_failed:
            problems.append("delivery failed")
        lines += [
            f"Status: {result.status}",
            f"Cars on the listing: {result.car_count if result.car_count is not None else '-'}",
            f"Changes: {len(result.events)} · picks: {len(result.picks)} · "
            f"user email sent: {'yes' if result.delivered else 'no'}",
            "",
            "Alerts:",
            *[f"- {a}" for a in result.alerts],
        ]
    if error:
        lines += ["", "Error:", error]
    lines += ["", f"Host: {socket.gethostname()}",
              "Check the run log: journalctl -u car-assistant.service --since today"]
    summary = problems[0] if problems else f"{len(result.alerts)} alert(s)"
    msg = EmailMessage()
    msg["Subject"] = f"[car-assistant] ALERT {local_date}: {summary}"
    msg["From"] = cfg["email"]["from"]
    msg["To"] = ", ".join(cfg["email"]["alert_to"])
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=cfg["email"]["from"].split("@")[-1] or None)
    msg.set_content("\n".join(lines) + "\n")
    return msg


def send(cfg: dict, msg: EmailMessage, smtp_factory=smtplib.SMTP_SSL) -> None:
    """Raises on failure; the caller logs it and the heartbeat /fail ping reports it."""
    if not cfg["email"]["alert_to"] or not cfg["email"]["from"]:
        raise RuntimeError("email.alert_to / email.from not set in config.yaml")
    password, _ = mailer.smtp_password(cfg)
    if not password:
        raise RuntimeError("GMAIL_APP_PASSWORD not found")
    e = cfg["email"]
    with smtp_factory(e["smtp_host"], e["smtp_port"], timeout=60) as smtp:
        smtp.login(e["from"], password)
        smtp.send_message(msg)
