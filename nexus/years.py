"""Year cut-offs that move forward with the calendar.

Several settings answer "what counts as recent?": Form D money raised since
a date, the year from which a funding figure counts as fresh, the year from
which funding university papers counts, and which calendar years of SEC
annual figures to fetch. Written as fixed years they quietly go stale - in
2027 a 2025 round would still read as fresh and SEC R&D would stop at 2025.
`auto` in config.yaml (the default) works them out from today's date; a
year or date written there instead is used as written.

The anchor is the latest calendar year whose ANNUAL figures are filed.
Companies file annual reports 60-90 days after the year ends, so until the
end of March the year just ended is not in yet:

    on 16 Dec 2026                 ->  2025
    1 Jan 2027 - 30 Mar 2027       ->  2025
    31 Mar 2027 onwards            ->  2026

(On 16 Dec 2026 this gives 2025, the value the settings held when they were
fixed years, so nothing changed for runs made before the switch.)
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

ANNUAL_FILED_AFTER_DAYS = 90
AUTO = "auto"


def latest_annual_year(today: Optional[date] = None) -> int:
    """The latest calendar year whose annual reports are due (year end +
    90 days has passed)."""
    today = today or date.today()
    y = today.year - 1
    if today >= date(y, 12, 31) + timedelta(days=ANNUAL_FILED_AFTER_DAYS):
        return y
    return y - 1


def is_auto(value) -> bool:
    """`auto` (any case) or a missing setting."""
    return value is None or (isinstance(value, str) and value.strip().lower() == AUTO)


def year_setting(value, today: Optional[date] = None) -> int:
    """A year from config.yaml: `auto` -> latest_annual_year, else the year
    written."""
    if is_auto(value):
        return latest_annual_year(today)
    return int(value)


def date_setting(value, today: Optional[date] = None) -> str:
    """A start date from config.yaml as 'YYYY-MM-DD': `auto` -> 1 January of
    latest_annual_year, else the date written."""
    if is_auto(value):
        return f"{latest_annual_year(today)}-01-01"
    return str(value)[:10]
