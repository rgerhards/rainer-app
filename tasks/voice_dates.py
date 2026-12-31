"""Build an editable suggestion from the transcript, never trust generated dates."""
import re
from datetime import date, timedelta

WEEK = "montag dienstag mittwoch donnerstag freitag samstag sonntag".split()
MONTH = "januar februar märz april mai juni juli august september oktober november dezember".split()
NUMBERS = "null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn siebzehn achtzehn neunzehn zwanzig einundzwanzig zweiundzwanzig dreiundzwanzig".split()
NUM = r"(?:\d{1,2}|ein|" + "|".join(NUMBERS) + ")"
DAY = re.compile(
    r"\b(?:heute|übermorgen|morgen|(?:nächsten? |kommenden? )?(?:" + "|".join(WEEK) +
    r")|in " + NUM + r" tagen?|\d{1,2}\.\s*(?:\d{1,2}\.|" + "|".join(MONTH) +
    r")(?:\s*\d{4})?)(?!\w)"
)
CLOCK = re.compile(
    rf"\b(?:(?P<part>halb|viertel nach|viertel vor|dreiviertel) (?P<target>{NUM})|"
    rf"(?P<hour>{NUM})(?::(?P<minute>\d{{2}})(?: uhr)?| uhr(?: (?P<after>\d{{1,2}})\b)?)|"
    rf"um (?P<plain>{NUM})(?![:.]\d| uhr\b))\b"
)
REMINDER = re.compile(r"\berinner\w*")


def number(token):
    if token.isdigit():
        return int(token)
    return 1 if token == "ein" else NUMBERS.index(token)


def day_for(token, base):
    if token in ("heute", "morgen", "übermorgen"):
        return base + timedelta(days=("heute", "morgen", "übermorgen").index(token))
    if token.startswith("in "):
        return base + timedelta(days=number(token.split()[1]))
    if token.split()[-1] in WEEK:
        delta = (WEEK.index(token.split()[-1]) - base.weekday()) % 7
        return base + timedelta(days=delta or 7)
    day, month, *year = token.replace(".", " ").split()
    month = int(month) if month.isdigit() else MONTH.index(month) + 1
    result = date(int(year[0]) if year else base.year, month, int(day))
    return result.replace(year=base.year + 1) if not year and result < base else result


def clock_for(text):
    matches = list(CLOCK.finditer(text))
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
    if hour < 12 and re.search(r"\b(?:nachmittags|abends|am nachmittag|am abend)\b", text):
        hour += 12
    return f"{hour:02}:{minute:02}"


def draft(text, title, recorded_on):
    result = dict(title=(title.strip() or text.strip())[:240], due="", due_time="",
                  remind_at="", reminder_mode="off", warning="")
    text = " ".join(text.lower().split())
    # Whisper sometimes splits the date. Keep the original transcript for review.
    # Limit the correction to time expressions, not "über morgen nachdenken".
    text = re.sub(
        r"(^|\b(?:bis|für|erinnere? mich) )über morgen\b|"
        r"\büber morgen (?=(?:um|früh|morgens|mittags|nachmittags|abends|\d{1,2})\b)",
        lambda match: match.group().replace("über morgen", "übermorgen"), text,
    )
    days = list(DAY.finditer(text))
    warning = "Bitte Datum und Uhrzeit prüfen und fehlende Angaben ergänzen."
    if not days or len(days) > 2:
        result["warning"] = warning
        return result
    for i, match in enumerate(days):
        start = days[i-1].end() if i else 0
        prefix = text[start:match.start()]
        end = days[i+1].start() if i+1 < len(days) else len(text)
        segment = text[match.end():end]
        reminder = REMINDER.search(prefix)
        if len(days) == 1 and not reminder and REMINDER.search(segment):
            reminder = True
        try:
            day = day_for(match.group(), recorded_on).isoformat()
            clock = clock_for(segment) or (clock_for(prefix) if not i else "")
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
