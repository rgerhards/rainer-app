import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlencode

from django.urls import reverse


MONTHS = (
    "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
)


def month_label(day):
    return f"{MONTHS[day.month - 1]} {day.year}"


def month_key(day):
    return day.isoformat()[:7]


def month_end(day):
    return day.replace(day=monthrange(day.year, day.month)[1])


def month_offset(day, delta):
    year, month = divmod(day.year * 12 + day.month - 1 + delta, 12)
    if 1 <= year <= 9999:
        return date(year, month + 1, 1)
    return None


def _read_month(value):
    if re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value or ""):
        year, month = map(int, value.split("-"))
        if year:
            return date(year, month, 1)
    return None


@dataclass(frozen=True)
class PurchasePeriod:
    start: date
    last_month: date
    mode: str = "month"

    @classmethod
    def month(cls, day):
        first = day.replace(day=1)
        return cls(first, first)

    @classmethod
    def year(cls, year):
        return cls(date(year, 1, 1), date(year, 12, 1), "year")

    @property
    def end(self):
        return month_end(self.last_month)

    @property
    def month_count(self):
        return (self.last_month.year - self.start.year) * 12 + self.last_month.month - self.start.month + 1

    @property
    def label(self):
        if self.mode == "year":
            return f"Kalenderjahr {self.start.year}"
        if self.start == self.last_month:
            return month_label(self.start)
        return f"{month_label(self.start)} bis {month_label(self.last_month)}"

    @property
    def fields(self):
        if self.mode == "year":
            return {"jahr": self.start.year}
        if self.mode == "range":
            return {"von": month_key(self.start), "bis": month_key(self.last_month)}
        return {"monat": month_key(self.start)}

    def includes(self, day):
        return day is not None and self.start <= day <= self.end

    def adjacent(self, direction):
        start = month_offset(self.start, direction * self.month_count)
        end = month_offset(self.last_month, direction * self.month_count)
        if start is not None and end is not None:
            return PurchasePeriod(start, end, self.mode)
        return None


def read_period(params, today):
    default = PurchasePeriod.month(today)
    if "von" in params or "bis" in params:
        start, end = _read_month(params.get("von")), _read_month(params.get("bis"))
        if start is None or end is None:
            return default, "Wähle für den Zeitraum einen gültigen Start- und Endmonat."
        if start > end:
            return default, "Der Endmonat muss auf den Startmonat folgen oder ihm entsprechen."
        return PurchasePeriod(start, end, "range"), ""
    if "jahr" in params:
        value = params.get("jahr")
        if re.fullmatch(r"[0-9]{1,4}", value or "") and int(value):
            return PurchasePeriod.year(int(value)), ""
        return default, "Wähle ein gültiges Kalenderjahr."
    if "monat" in params:
        month = _read_month(params.get("monat"))
        if month is None:
            return default, "Wähle einen gültigen Monat."
        return PurchasePeriod.month(month), ""
    return default, ""


def period_url(route, period, *, args=None, receipt_id=None, page=None):
    params = period.fields
    if receipt_id:
        params["beleg"] = receipt_id
    if page and page != 1:
        params["seite"] = page
    return f"{reverse(route, args=args)}?{urlencode(params)}"


def numeric_id(value):
    if re.fullmatch(r"[0-9]{1,18}", value or ""):
        return int(value)
    return None
