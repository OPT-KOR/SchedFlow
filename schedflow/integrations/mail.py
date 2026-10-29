"""Correo: siempre se registra en `outbox`; si hay SMTP configurado también se envía."""
from __future__ import annotations

import smtplib
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage

from ..automata.formats import validate_email
from ..db.database import Database
from ..timeutil import FMT


class Mailer:
    def __init__(self, db: Database, smtp: dict | None = None) -> None:
        """smtp = {host, port, user, password, sender} o None (sólo cola local)."""
        self.db, self.smtp = db, smtp

    def send(self, to: str, subject: str, body: str) -> dict:
        ok, to, err = validate_email(to)
        if not ok:
            return {"ok": False, "error": err}
        oid = self.db.insert("outbox", destino=to, asunto=subject, cuerpo=body)
        if not self.smtp:
            return {"ok": True, "outbox_id": oid, "estado": "pendiente"}
        try:
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = self.smtp["sender"], to, subject
            msg.set_content(body)
            with smtplib.SMTP(self.smtp["host"], int(self.smtp.get("port", 587)), timeout=15) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(self.smtp["user"], self.smtp["password"])
                s.send_message(msg)
            self.db.execute("UPDATE outbox SET estado='enviado', enviado_en=? WHERE id=?",
                            (datetime.now(timezone.utc).strftime(FMT), oid))
            return {"ok": True, "outbox_id": oid, "estado": "enviado"}
        except Exception as e:  # red, credenciales...
            self.db.execute("UPDATE outbox SET estado='error', error=? WHERE id=?", (str(e)[:300], oid))
            return {"ok": False, "outbox_id": oid, "error": "smtp_fallo"}
