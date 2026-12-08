"""Recurring schedules as five-field cron expressions in local time: minute hour day-of-month month day-of-week.

daily, weekdays, weekly, monthly and yearly are stored as cron too, so one engine handles every kind:
    daily at 12:00            -> "0 12 * * *"
    weekdays at 09:30         -> "30 9 * * 1-5"
    weekly Mon and Thu 10:00  -> "0 10 * * 1,4"
    monthly on the 1st 08:00  -> "0 8 1 * *"
    yearly on 26 Jan 09:00    -> "0 9 26 1 *"
Day of week: 0 or 7 = Sunday, 1 = Monday ... 6 = Saturday. As in standard cron, when both day of month and
day of week are restricted, a date matches if either does.
"""
from __future__ import annotations

from datetime import date, time

FIELDS = (("minute", 0, 59), ("hour", 0, 23), ("day of month", 1, 31), ("month", 1, 12), ("day of week", 0, 7))
DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]


class CronError(ValueError):
    pass


def _field(text: str, name: str, lo: int, hi: int) -> set[int]:
    out: set[int] = set()
    for part in text.split(","):
        step = 1
        if "/" in part:
            part, s = part.split("/", 1)
            if not s.isdigit() or int(s) < 1:
                raise CronError(f"Bad step in {name}: {s}")
            step = int(s)
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            x, y = part.split("-", 1)
            if not (x.isdigit() and y.isdigit()):
                raise CronError(f"Bad range in {name}: {part}")
            a, b = int(x), int(y)
        elif part.isdigit():
            a = b = int(part)
        else:
            raise CronError(f"Bad value in {name}: {part or 'empty'}")
        if not (lo <= a <= hi and lo <= b <= hi and a <= b):
            raise CronError(f"{name.capitalize()} must be between {lo} and {hi}")
        out.update(range(a, b + 1, step))
    return out


def parse(expr: str) -> tuple[set[int], set[int], set[int], set[int], set[int], bool, bool]:
    parts = (expr or "").split()
    if len(parts) != 5:
        raise CronError("A schedule needs 5 parts: minute hour day-of-month month day-of-week")
    sets = [_field(p, n, lo, hi) for p, (n, lo, hi) in zip(parts, FIELDS)]
    dow = {d % 7 for d in sets[4]}
    if len(sets[0]) * len(sets[1]) > 48:
        raise CronError("At most 48 times a day")
    return sets[0], sets[1], sets[2], sets[3], dow, parts[2] != "*", parts[4] != "*"


def validate(expr: str) -> str:
    parse(expr)
    return " ".join(expr.split())


def times_on(expr: str, d: date) -> list[time]:
    """The local times this schedule fires on date d (empty when it doesn't fire that day)."""
    minutes, hours, dom, months, dow, dom_set, dow_set = parse(expr)
    if d.month not in months:
        return []
    cron_dow = (d.weekday() + 1) % 7  # Python Monday=0 -> cron Monday=1, Sunday=0
    day_ok = (d.day in dom or cron_dow in dow) if (dom_set and dow_set) else (d.day in dom and cron_dow in dow)
    if not day_ok:
        return []
    return sorted(time(h, m) for h in hours for m in minutes)


def build(recurrence: str, at: str = "12:00", weekdays: list[int] | None = None, day: int = 1, month: int = 1,
          custom: str = "") -> str:
    """The cron expression for a recurrence chosen in the form."""
    try:
        hh, mm = (int(x) for x in at.split(":"))
    except ValueError as exc:
        raise CronError("Time must be HH:MM") from exc
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise CronError("Time must be HH:MM")
    if recurrence == "daily":
        return f"{mm} {hh} * * *"
    if recurrence == "weekdays":
        return f"{mm} {hh} * * 1-5"
    if recurrence == "weekly":
        days = sorted({int(d) % 7 for d in (weekdays or [])})
        if not days:
            raise CronError("Choose at least one day of the week")
        return f"{mm} {hh} * * {','.join(map(str, days))}"
    if recurrence == "monthly":
        if not 1 <= day <= 31:
            raise CronError("Day of month must be 1 to 31")
        return f"{mm} {hh} {day} * *"
    if recurrence == "yearly":
        if not (1 <= month <= 12 and 1 <= day <= 31):
            raise CronError("Choose a valid day and month")
        date(2000, month, day)  # raises for 31 February
        return f"{mm} {hh} {day} {month} *"
    if recurrence == "custom":
        return validate(custom)
    raise CronError("Choose how often it repeats")


def describe(expr: str) -> str:
    """Plain words for common schedules; the expression itself otherwise."""
    try:
        parts = expr.split()
        m, h, dom, mon, dow = parts
        at = f"{int(h):02d}:{int(m):02d}" if m.isdigit() and h.isdigit() else None
    except (ValueError, AttributeError):
        return expr
    if at and dom == "*" and mon == "*":
        if dow == "*":
            return f"Every day at {at}"
        if dow == "1-5":
            return f"Weekdays at {at}"
        if all(x.isdigit() for x in dow.split(",")):
            return "Every " + ", ".join(DAY_NAMES[int(x) % 7] for x in dow.split(",")) + f" at {at}"
    if at and dom.isdigit() and mon == "*" and dow == "*":
        return f"Monthly on day {dom} at {at}"
    if at and dom.isdigit() and mon.isdigit() and dow == "*":
        return f"Every year on {int(dom)} {date(2000, int(mon), 1):%B} at {at}"
    return f"Custom: {expr}"
