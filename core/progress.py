"""Self-logged conservation progress: kWh shifted, peak reduction, CO2 and cost, streaks and a goal.

Entries are what the user *planned* and chose to log (a day's schedule's modelled effect), not
metered savings. Stored in a local JSON file (gitignored) so a streak can span days.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

PROGRESS_PATH = Path(__file__).resolve().parents[1] / "progress.json"
DEFAULT_DAILY_GOAL_KWH = 1.5  # kWh moved out of the evening peak per day; adjustable in the UI


@dataclass
class DayEntry:
    kwh_shifted: float
    peak_kw_avoided: float
    co2_lb_avoided: float
    usd_saved: float


def load(path: Path = PROGRESS_PATH) -> dict[str, DayEntry]:
    try:
        raw = json.loads(path.read_text())
        return {day: DayEntry(**entry) for day, entry in raw.items()}
    except (OSError, ValueError, TypeError):
        return {}


def log_day(day: date, entry: DayEntry, path: Path = PROGRESS_PATH) -> dict[str, DayEntry]:
    """Record (or replace) a day's entry. Overwriting keeps repeated clicks from double counting."""
    log = load(path)
    log[day.isoformat()] = entry
    try:
        path.write_text(json.dumps({d: asdict(e) for d, e in sorted(log.items())}, indent=2))
    except OSError:
        pass
    return log


def met_goal_days(log: dict[str, DayEntry], goal_kwh: float) -> set[date]:
    return {date.fromisoformat(d) for d, e in log.items() if e.kwh_shifted >= goal_kwh}


def current_streak(log: dict[str, DayEntry], today: date, goal_kwh: float) -> int:
    """Consecutive goal-meeting days ending today, or ending yesterday if today isn't logged yet
    (so an unfinished day never zeroes a streak)."""
    days = met_goal_days(log, goal_kwh)
    cursor = today if today in days else today - timedelta(days=1)
    streak = 0
    while cursor in days:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def totals(log: dict[str, DayEntry]) -> DayEntry:
    return DayEntry(
        sum(e.kwh_shifted for e in log.values()),
        max((e.peak_kw_avoided for e in log.values()), default=0.0),
        sum(e.co2_lb_avoided for e in log.values()),
        sum(e.usd_saved for e in log.values()),
    )
