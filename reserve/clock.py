import re
from datetime import datetime, time, timedelta, timezone as utc_zone
from zoneinfo import ZoneInfo

import jdatetime

TEHRAN = ZoneInfo("Asia/Tehran")
DAYS = ["شنبه", "یکشنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه"]
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def jalali(day):
    value = jdatetime.date.fromgregorian(date=day)
    return f"{value.year:04d}/{value.month:02d}/{value.day:02d}"


def local(value):
    return value.astimezone(TEHRAN)


def label(value):
    value = local(value)
    return f"{jalali(value.date())} · {value:%H:%M}"


def combine(day, hour=time.min):
    return datetime.combine(day, hour, TEHRAN)


def parse(date, hour):
    date = date.translate(DIGITS)
    hour = hour.translate(DIGITS)
    if not re.fullmatch(r"[0-9]{4}/[0-9]{1,2}/[0-9]{1,2}", date):
        raise ValueError
    if not re.fullmatch(r"[0-9]{1,2}:[0-9]{2}", hour):
        raise ValueError
    day = jdatetime.date(*map(int, date.split("/"))).togregorian()
    value = combine(day, time(*map(int, hour.split(":"))))
    return value.astimezone(utc_zone.utc)


def week(now):
    today = local(now).date()
    first = today - timedelta(days=(today.weekday() + 2) % 7)
    return [first + timedelta(days=i) for i in range(7)]


def calendar_days(days, bookings, now):
    columns = []
    for name, day in zip(DAYS, days):
        start, end = combine(day), combine(day + timedelta(days=1))
        events = []
        for booking in bookings:
            a, b = max(local(booking.start), start), min(local(booking.end), end)
            if a >= b:
                continue
            events.append({
                "booking": booking, "top": round((a - start).total_seconds() / 60, 2),
                "height": round((b - a).total_seconds() / 60, 2),
                "hours": f"{a:%H:%M}–" + ("24:00" if b == end else b.strftime("%H:%M")),
            })
        hours = [{"hour": f"{i:02d}:00", "past": combine(day, time(i)) <= now}
                 for i in range(24)]
        columns.append({"name": name, "date": jalali(day), "events": events, "hours": hours,
                        "today": local(now).date() == day})
    return columns
