"""Fail-closed, persistent request reservation (all attempted requests count)."""
import asyncio
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .const import MONTH_LIMIT, WARN_LIMIT


class BudgetExceeded(Exception):
    pass


class Budget:
    def __init__(self, store, initial=None, clock=lambda: datetime.now(timezone.utc)):
        self.store = store
        self.clock = clock
        self.lock = asyncio.Lock()
        self.data = initial if isinstance(initial, dict) else {}
        if self.data and (not isinstance(self.data.get("count"), int)
                          or self.data["count"] < 0):
            raise ValueError("invalid_budget_storage")

    def month(self):
        # Conservative China billing calendar; no reset on HA local timezone changes.
        return self.clock().astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m")

    def count(self):
        return self.data.get("count", 0) if self.data.get("month") == self.month() else 0

    def status(self):
        count = self.count()
        return {"month": self.month(), "requests": count, "limit": MONTH_LIMIT,
                "state": "blocked" if count >= MONTH_LIMIT else "warning" if count >= WARN_LIMIT else "ok"}

    async def reserve(self, optional=False):
        async with self.lock:
            count = self.count()
            if count >= MONTH_LIMIT or (optional and count >= WARN_LIMIT):
                raise BudgetExceeded("request_budget")
            data = {"month": self.month(), "count": count + 1}
            # A failed storage write must not allow a network request.
            await self.store.async_save(data)
            self.data = data
