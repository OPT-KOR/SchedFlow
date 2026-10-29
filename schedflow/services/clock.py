from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo


class Clock:
    def __init__(self, tz: str = "America/Mexico_City") -> None:
        self.tz = tz

    def now(self) -> datetime:
        return datetime.now(ZoneInfo(self.tz))


class FixedClock(Clock):
    """Reloj controlable para pruebas deterministas."""

    def __init__(self, now: datetime, tz: str = "America/Mexico_City") -> None:
        super().__init__(tz)
        self._now = now.replace(tzinfo=ZoneInfo(tz)) if now.tzinfo is None else now

    def now(self) -> datetime:
        return self._now

    def set(self, now: datetime) -> None:
        self._now = now.replace(tzinfo=ZoneInfo(self.tz)) if now.tzinfo is None else now
