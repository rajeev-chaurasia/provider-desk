"""The desk's notion of now.

Domain code never reads the wall clock, so a scenario replayed tomorrow writes
exactly the rows it wrote today.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class Clock:
    today: date = date(2026, 12, 3)
    time: str = "17:30"

    def stamp(self) -> str:
        return f"{self.today.isoformat()}T{self.time}"

    def later(self, hours: int) -> str:
        h, m = (int(x) for x in self.time.split(":"))
        day = self.today + timedelta(days=(h + hours) // 24)
        return f"{day.isoformat()}T{(h + hours) % 24:02d}:{m:02d}"


WORLD = Clock()
