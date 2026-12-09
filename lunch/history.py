from dataclasses import dataclass
from datetime import date


@dataclass
class MealHistory:
    meal: str
    last_date: date
    weekend: int = 0
    weekday: int = 0

    @property
    def count(self):
        return self.weekend + self.weekday


def repeated_meals(entries, filter_key):
    """Compare complete texts from newest to oldest and count only recorded meals."""
    history = {}
    for day, meal in entries.values_list("date", "meal").iterator():
        key = meal.strip().casefold()
        if key not in history:
            history[key] = MealHistory(meal, day)
        if day.weekday() >= 5:
            history[key].weekend += 1
        else:
            history[key].weekday += 1

    if filter_key == "wochenende":
        matching = [item for item in history.values() if item.weekend >= 2 and item.weekend > item.weekday]
        return sorted(matching, key=lambda item: (item.weekend, item.last_date), reverse=True)
    if filter_key == "werktage":
        matching = [item for item in history.values() if item.weekday >= 2 and item.weekday > item.weekend]
        return sorted(matching, key=lambda item: (item.weekday, item.last_date), reverse=True)
    return sorted(
        (item for item in history.values() if item.count >= 2),
        key=lambda item: item.last_date,
    )
