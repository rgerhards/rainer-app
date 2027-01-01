"""Build an editable suggestion from the transcript, never trust generated dates."""
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

WEEK = "montag dienstag mittwoch donnerstag freitag samstag sonntag".split()
MONTH = "januar februar märz april mai juni juli august september oktober november dezember".split()
NUMBERS = "null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn siebzehn achtzehn neunzehn zwanzig einundzwanzig zweiundzwanzig dreiundzwanzig".split()
NUM = r"(?:\d{1,2}|ein|" + "|".join(NUMBERS) + ")"
WEEKDAYS = "|".join(WEEK)
DAY = re.compile(
    rf"\b(?:heute|übermorgen|morgen|(?:nächsten? |kommenden? )?(?:{WEEKDAYS})s?"
    r"|in " + NUM + r" tagen?|\d{1,2}\.\s*(?:\d{1,2}\.|" + "|".join(MONTH) +
    r")(?:\s*\d{4})?)(?!\w)"
)
CLOCK = re.compile(
    rf"\b(?:(?P<part>halb|viertel nach|viertel vor|dreiviertel) (?P<target>{NUM})|"
    rf"(?P<hour>{NUM})(?:(?::(?P<minute>\d{{2}})(?: uhr)?)|"
    rf" uhr(?: (?P<after>\d{{1,2}})\b)?)|"
    rf"um (?P<plain>{NUM})(?![:.]\d| uhr\b))\b"
)
REMINDER = re.compile(r"\berinner\w*")
BERLIN = ZoneInfo("Europe/Berlin")
ORDINALS = {"zweiten": 2, "dritten": 3, "vierten": 4, "fünften": 5,
            "sechsten": 6, "siebten": 7, "achten": 8, "neunten": 9, "zehnten": 10}
WEEKDAY_ADVERB = re.compile(rf"\b({WEEKDAYS})s\b")
REPEAT_DAILY = re.compile(r"\b(?:täglich|jeden tag|jeden morgen|jeden abend|jeden mittag)\b")
REPEAT_WEEKDAY = re.compile(
    rf"\bjeden(?:\s+(?P<ordinal>{'|'.join(ORDINALS)}))?\s+(?P<weekday>{WEEKDAYS})\b"
)
REPEAT_DAYS = re.compile(rf"\balle (?P<count>{NUM}) tage?\b")
REPEAT_WEEKS = re.compile(rf"\balle (?P<count>{NUM}) wochen?\b")
REPEAT_AMBIGUOUS = re.compile(
    r"\b(?:jedes mal|immer wenn|monatlich|jeden monat|alle \w+ monate?|"
    r"jeden werktag|werktags|an werktagen|montag bis freitag)\b"
)
WEEKLY_CUE = re.compile(
    rf"\b(?:jede woche|wöchentlich) (?:am )?(?:{WEEKDAYS})\b"
    rf"|\b(?:{WEEKDAYS}), (?:jede woche|wöchentlich)(?!\w)"
)
ONCE_OR_NEGATED = re.compile(r"\beinmalig\b|\b(?:nicht|nie) (?:jede woche|wöchentlich)\b")
ALTERNATIVE_CLOCK = re.compile(rf"\bum (?:punkt (?P<hour>{NUM})|viertel (?P<quarter>{NUM}))\b")


def number(token):
    if token.isdigit():
        return int(token)
    return 1 if token == "ein" else NUMBERS.index(token)


def day_for(token, base):
    if token in ("heute", "morgen", "übermorgen"):
        return base + timedelta(days=("heute", "morgen", "übermorgen").index(token))
    if token.startswith("in "):
        return base + timedelta(days=number(token.split()[1]))
    weekday = token.split()[-1].removesuffix("s")
    if weekday in WEEK:
        delta = (WEEK.index(weekday) - base.weekday()) % 7
        return base + timedelta(days=delta or 7)
    day, month, *year = token.replace(".", " ").split()
    month = int(month) if month.isdigit() else MONTH.index(month) + 1
    result = date(int(year[0]) if year else base.year, month, int(day))
    return result.replace(year=base.year + 1) if not year and result < base else result


def clock_for(text):
    # Strip calendar dates before looking for numeric clocks (e.g. 02.01.2027).
    month_names = "|".join(MONTH)
    date_text = re.sub(
        rf"\b\d{{1,2}}\.\s*(?:\d{{1,2}}\.(?:\s*\d{{4}})?|(?:{month_names})(?:\s*\d{{4}})?)\b",
        " ", text,
    )
    # German dotted clock notation is accepted only with an explicit time cue.
    date_text = re.sub(r"\bum (\d{1,2})\.(\d{2})(?![\d.])", r"um \1:\2", date_text)
    date_text = re.sub(r"\b(\d{1,2})\.(\d{2})(?= uhr\b)", r"\1:\2", date_text)
    matches = list(CLOCK.finditer(date_text))
    if not matches:
        return ""
    match = matches[-1]
    hour = number(match["target"] or match["hour"] or match["plain"])
    minute = int(match["minute"] or match["after"] or 0)
    if hour > 23 or minute > 59:
        raise ValueError
    if match["part"]:
        offset = {"halb": -30, "viertel vor": -15, "dreiviertel": -15, "viertel nach": 15}
        hour, minute = divmod((hour * 60 + offset[match["part"]]) % 1440, 60)
    if hour < 12 and re.search(r"\b(?:nachmittags|abends|am nachmittag|am abend|jeden abend)\b", text):
        hour += 12
    return f"{hour:02}:{minute:02}"


def repeat_interval(text):
    if REPEAT_AMBIGUOUS.search(text):
        return 0, True
    daily = list(REPEAT_DAILY.finditer(text))
    weekdays = list(REPEAT_WEEKDAY.finditer(text))
    days = list(REPEAT_DAYS.finditer(text))
    weeks = list(REPEAT_WEEKS.finditer(text))
    matches = len(daily) + len(weekdays) + len(days) + len(weeks)
    adverbs = list(WEEKDAY_ADVERB.finditer(text))
    # In "alle zwei Wochen dienstags", the adverb supplies the weekday.
    if matches > 1 or len(adverbs) > 1 or (adverbs and matches and not weeks):
        return 0, True
    if daily:
        return 1, False
    if weekdays:
        return 7 * ORDINALS.get(weekdays[0]["ordinal"], 1), False
    if days:
        return number(days[0]["count"]), False
    if weeks:
        return 7 * number(weeks[0]["count"]), False
    if adverbs:
        return 7, False
    return 0, False


def _weekday_suggestion(suggestion, days, text):
    if len(days) != 1 or REMINDER.search(text) or not isinstance(suggestion, dict):
        return {}
    weekday = days[0].group().split()[-1].removesuffix("s")
    tag = suggestion.get("tag")
    if weekday in WEEK and isinstance(tag, str) and tag.lower() == weekday:
        return suggestion
    return {}


def _supported_suggested_clock(text, proposed):
    matches = list(ALTERNATIVE_CLOCK.finditer(text))
    if not isinstance(proposed, str) or len(matches) != 1:
        return ""
    match = matches[0]
    hour = number(match["hour"] or match["quarter"])
    if hour > 23:
        return ""
    literal = f"um {hour} uhr" if match["hour"] else f"{(hour - 1) % 24:02}:15"
    normalized = text[:match.start()] + literal + text[match.end():]
    return proposed if clock_for(normalized) == proposed else ""


def _nearest_reminder(day, clock, now):
    hour, minute = map(int, clock.split(":"))
    current = now or datetime.combine(day, time.min)
    current = current.astimezone(BERLIN) if current.tzinfo else current.replace(tzinfo=BERLIN)
    target = datetime.combine(current.date(), time(hour, minute), tzinfo=BERLIN)
    if target <= current:
        target += timedelta(days=1)
    return target.strftime("%Y-%m-%dT%H:%M")


def _review_title(text, title, fragment):
    # Only remove a duplicated schedule when the model copied the entire
    # transcript and the separate fragment contains no task words.
    title = title.strip()
    if not isinstance(fragment, str) or title != text.strip().rstrip("."):
        return title
    fragment = fragment.strip()
    if not title.startswith(fragment + " "):
        return title
    day, sep, clock = fragment.lower().partition(" um ")
    day = re.sub(r" (morgens|mittags|nachmittags|abends)$", "", day)
    recurring = REPEAT_WEEKDAY.fullmatch(day) or WEEKDAY_ADVERB.fullmatch(day)
    if sep and recurring and (CLOCK.fullmatch("um " + clock) or CLOCK.fullmatch(clock)):
        return title[len(fragment):].strip() or title
    return title


def draft(text, title, recorded_on, *, now=None, suggestion=None, fragment=None):
    title = _review_title(text, title, fragment)
    result = dict(title=(title.strip() or text.strip())[:240], due="", due_time="",
                  remind_at="", reminder_mode="off", repeat_days=0, warning="")
    text = " ".join(text.lower().split())
    # Whisper sometimes splits the date. Keep the original transcript for review.
    # Limit the correction to time expressions, not "über morgen nachdenken".
    text = re.sub(
        r"(^|\b(?:bis|für|erinnere? mich) )über morgen\b|"
        r"\büber morgen (?=(?:um|früh|morgens|mittags|nachmittags|abends|\d{1,2})\b)",
        lambda match: match.group().replace("über morgen", "übermorgen"), text,
    )
    repeat_days, ambiguous_repeat = repeat_interval(text)
    result["repeat_days"] = repeat_days
    if ambiguous_repeat:
        result["warning"] = "Die Wiederholung ist unklar. Bitte Datum und Abstand in Tagen selbst festlegen."
        return result
    schedule_text = re.sub(r"\bjeden morgen\b", "jeden tag", text)
    days = list(DAY.finditer(schedule_text))
    warning = "Bitte Datum und Uhrzeit prüfen und fehlende Angaben ergänzen."
    if len(days) > 2:
        result["warning"] = warning
        return result
    if not days:
        try:
            clock = clock_for(text)
        except ValueError:
            clock = ""
        if repeat_days and clock:
            result.update(reminder_mode="custom", remind_at=_nearest_reminder(recorded_on, clock, now))
        else:
            result["warning"] = warning
        return result
    supported = _weekday_suggestion(suggestion, days, schedule_text)
    suggested_weeks = supported.get("wochen")
    if (
        not repeat_days and type(suggested_weeks) is int and suggested_weeks == 1
        and WEEKLY_CUE.search(schedule_text) and not ONCE_OR_NEGATED.search(schedule_text)
    ):
        result["repeat_days"] = 7
    for i, match in enumerate(days):
        start = days[i-1].end() if i else 0
        prefix = schedule_text[start:match.start()]
        end = days[i+1].start() if i+1 < len(days) else len(schedule_text)
        segment = schedule_text[match.end():end]
        reminder = REMINDER.search(prefix)
        if len(days) == 1 and not reminder and REMINDER.search(segment):
            reminder = True
        try:
            day = day_for(match.group(), recorded_on).isoformat()
            if len(days) == 1 and not reminder and match.group().split()[-1].removesuffix("s") in WEEK:
                # The daypart and the clock can be on opposite sides of the weekday.
                clock = clock_for(schedule_text)
            else:
                clock = clock_for(segment) or (clock_for(prefix) if not i else "")
            if not clock and supported:
                clock = _supported_suggested_clock(schedule_text, supported.get("zeit"))
        except (ValueError, OverflowError):
            result["warning"] = warning
            continue
        if reminder and not result["remind_at"]:
            result.update(reminder_mode="custom", remind_at=f"{day}T{clock or '09:00'}")
            if not clock:
                result["warning"] = "09:00 Uhr ist vorgeschlagen. Bitte die Erinnerungszeit prüfen."
        elif not result["due"]:
            result.update(due=day, due_time=clock)
            if clock and not result["remind_at"]:
                result["reminder_mode"] = "due"
            if not clock and re.search(r"\b(um|uhr|früh|abends|morgens)\b", segment):
                result["warning"] = warning
        else:
            result["warning"] = warning
    return result
