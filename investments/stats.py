"""Langzeitstatistik aus Stichtagswerten und Buchungen.

Der Wert einer Anlage an einem Tag ist ihr letzter bekannter Stichtagswert
(fortgeschrieben), ab dem Auflösungsdatum 0 €. Eingezahltes Kapital ergibt sich
aus Einzahlungen minus Auszahlungen plus separat bezahlten Gebühren. Gewinn =
Wert − eingezahltes Kapital + ausgezahlte Erträge; er wird nur für Anlagen mit
erfassten Buchungen ausgewiesen.
"""
import calendar
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from . import access
from .models import Asset, Transaction

ZERO = Decimal("0.00")
STALE_AFTER = timedelta(days=92)


def month_end(day):
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def month_ends(first, last):
    current = month_end(first)
    while current < last:
        yield current
        following = current + timedelta(days=1)
        current = month_end(following)
    yield last


@dataclass(frozen=True)
class HoldingResult:
    cost: Decimal
    value: Decimal
    count: int = 1
    estimated_count: int = 0

    @property
    def change(self):
        return self.value - self.cost

    @property
    def percent(self):
        return self.change * 100 / self.cost if self.cost else None


@dataclass
class Position:
    asset: Asset
    value: Decimal = ZERO
    valued_on: date | None = None
    quantity: Decimal | None = None
    invested: Decimal = ZERO
    income: Decimal = ZERO
    has_flows: bool = False
    stale: bool = False

    @property
    def gain(self):
        return self.value - self.invested + self.income if self.has_flows else None

    closed: bool = False

    @property
    def holding(self):
        if self.closed or not self.valued_on or (self.quantity is not None and self.quantity <= 0):
            return None
        cost = self.asset.entry_total
        if self.asset.entry_price is not None:
            if cost is not None or not self.quantity:
                return None
            cost = self.asset.entry_price * self.quantity
        if cost is None:
            return None
        return HoldingResult(cost, self.value, estimated_count=int(self.asset.entry_estimated))


@dataclass
class Group:
    key: str
    label: str
    value: Decimal = ZERO
    invested: Decimal = ZERO
    income: Decimal = ZERO
    gain: Decimal | None = None
    share: Decimal | None = None
    positions: list = field(default_factory=list)

    @property
    def holding(self):
        known = [result for p in self.positions if (result := p.holding) is not None]
        if known:
            return HoldingResult(
                sum(r.cost for r in known), sum(r.value for r in known), len(known),
                estimated_count=sum(r.estimated_count for r in known),
            )
        return None


class Portfolio:
    def __init__(self, user, today, *, depot=None):
        self.today = today
        assets = access.assets(user)
        values = access.valuations(user)
        flows = access.transactions(user)
        if depot is not None:
            assets = assets.filter(account=depot)
            values = values.filter(asset__account=depot)
            flows = flows.filter(asset__account=depot)
        self.assets = list(assets)
        self._values = defaultdict(list)
        for asset_id, day, value, quantity in (
            values.order_by("date", "pk").values_list("asset_id", "date", "value", "quantity")
        ):
            self._values[asset_id].append((day, value, quantity))
        self._dates = {key: [row[0] for row in rows] for key, rows in self._values.items()}
        self._flows = defaultdict(list)
        for asset_id, day, kind, amount in (
            flows.order_by("date", "pk").values_list("asset_id", "date", "kind", "amount")
        ):
            self._flows[asset_id].append((day, kind, amount))
        self._cum = {}
        self.positions = [self._position(asset) for asset in self.assets]

    @property
    def empty(self):
        return not self._values and not self._flows

    @staticmethod
    def closed_by(asset, day):
        closed = [value for value in (asset.closed_on, asset.account.closed_on) if value]
        return bool(closed) and min(closed) <= day

    def value_at(self, asset, day):
        """Letzter Stichtagswert; vor dem ersten Wert gilt das bis dahin eingezahlte Kapital."""
        if self.closed_by(asset, day):
            return ZERO
        index = bisect_right(self._dates.get(asset.pk, []), day)
        if index:
            return self._values[asset.pk][index - 1][1]
        return max(self._flows_at(asset, day)[0], ZERO)

    def opening_value(self, asset, after, until):
        """Erster Stichtagswert einer Anlage ohne Buchungen gilt als Anfangsbestand, nicht als Gewinn."""
        if self._flows.get(asset.pk) or not self._values.get(asset.pk):
            return ZERO
        first_day, first_value, _ = self._values[asset.pk][0]
        return first_value if after < first_day <= until else ZERO

    def _cumulative(self, asset_id):
        if asset_id not in self._cum:
            days, invested, income = [], [], []
            total_invested = total_income = ZERO
            for flow_day, kind, amount in self._flows.get(asset_id, []):
                total_invested += Transaction.INVESTED_SIGN[kind] * amount
                if kind == Transaction.Kind.INCOME:
                    total_income += amount
                days.append(flow_day)
                invested.append(total_invested)
                income.append(total_income)
            self._cum[asset_id] = (days, invested, income)
        return self._cum[asset_id]

    def _flows_at(self, asset, day):
        days, invested, income = self._cumulative(asset.pk)
        index = bisect_right(days, day)
        return (invested[index - 1], income[index - 1]) if index else (ZERO, ZERO)

    def flows_until(self, asset, day, after=None):
        invested, income = self._flows_at(asset, day)
        if after is not None:
            before_invested, before_income = self._flows_at(asset, after)
            invested, income = invested - before_invested, income - before_income
        return invested, income

    def _position(self, asset):
        position = Position(asset)
        rows = self._values.get(asset.pk)
        index = bisect_right(self._dates.get(asset.pk, []), self.today)
        if index:
            position.valued_on, _, position.quantity = rows[index - 1]
        position.value = self.value_at(asset, self.today)
        position.closed = self.closed_by(asset, self.today)
        position.invested, position.income = self.flows_until(asset, self.today)
        position.has_flows = bool(self._flows.get(asset.pk))
        position.stale = (
            not position.closed and position.valued_on is not None
            and self.today - position.valued_on > STALE_AFTER
        )
        return position

    # Aggregation --------------------------------------------------------
    def totals(self):
        total = Group("total", "Gesamt")
        for position in self.positions:
            self._add(total, position)
        return total

    @staticmethod
    def _add(group, position):
        group.value += position.value
        if position.has_flows:
            group.invested += position.invested
            group.income += position.income
            group.gain = (group.gain or ZERO) + position.gain
        group.positions.append(position)

    def _groups(self, key_label):
        groups = {}
        for position in self.positions:
            key, label = key_label(position.asset)
            group = groups.setdefault(key, Group(key, label))
            self._add(group, position)
        total = sum((group.value for group in groups.values()), ZERO)
        result = sorted(groups.values(), key=lambda group: (-group.value, group.label))
        for group in result:
            group.share = (group.value / total * 100) if total else None
        return result

    def by_institution(self):
        return self._groups(lambda asset: (
            f"bank-{asset.account.institution_id}", asset.account.institution.name,
        ))

    def by_asset_class(self):
        return self._groups(lambda asset: (asset.asset_class, asset.get_asset_class_display()))

    def by_account(self):
        return self._groups(lambda asset: (f"depot-{asset.account_id}", str(asset.account)))

    def stale_positions(self):
        return [position for position in self.positions if position.stale]

    def unvalued_positions(self):
        return [p for p in self.positions if p.valued_on is None and not p.closed]

    # Zeitreihen ---------------------------------------------------------
    def asset_history(self, asset):
        """Actual recorded snapshots, with unit prices only where quantity is known."""
        return [
            {
                "date": day.isoformat(),
                "value": value,
                "unit_price": value / quantity if quantity is not None and quantity > 0 else None,
            }
            for day, value, quantity in self._values.get(asset.pk, ())
        ]

    def first_day(self):
        days = [rows[0][0] for rows in self._values.values()] + [rows[0][0] for rows in self._flows.values()]
        return min(days) if days else None

    def timeline(self):
        first = self.first_day()
        if first is None or first > self.today:
            return []
        points = []
        for day in month_ends(first, self.today):
            value = sum((self.value_at(asset, day) for asset in self.assets), ZERO)
            invested = sum((self.flows_until(asset, day)[0] for asset in self.assets), ZERO)
            points.append({"date": day, "value": value, "invested": invested})
        return points

    def yearly(self):
        first = self.first_day()
        if first is None or first > self.today:
            return []
        rows = []
        previous_end = date(first.year - 1, 12, 31)
        start_value = ZERO
        for year in range(first.year, self.today.year + 1):
            end = min(date(year, 12, 31), self.today)
            end_value = sum((self.value_at(asset, end) for asset in self.assets), ZERO)
            net_flow = income = ZERO
            for asset in self.assets:
                flow, paid = self.flows_until(asset, end, after=previous_end)
                net_flow += flow + self.opening_value(asset, previous_end, end)
                income += paid
            change = end_value - start_value - net_flow + income
            base = start_value + net_flow / 2
            rows.append({
                "year": year, "end": end, "start_value": start_value, "end_value": end_value,
                "net_flow": net_flow, "income": income, "change": change,
                "percent": (change / base * 100) if base > 0 else None,
            })
            start_value, previous_end = end_value, end
        rows.reverse()
        return rows

    def yearly_by(self, grouping):
        """Jahresendwerte je Bank oder Anlageklasse (Spalten nach heutigem Wert)."""
        groups = self.by_institution() if grouping == "bank" else self.by_asset_class()
        first = self.first_day()
        if first is None or first > self.today:
            return groups, []
        key_of = {position.asset.pk: group.key for group in groups for position in group.positions}
        rows = []
        for year in range(self.today.year, first.year - 1, -1):
            end = min(date(year, 12, 31), self.today)
            values = defaultdict(lambda: ZERO)
            for asset in self.assets:
                values[key_of[asset.pk]] += self.value_at(asset, end)
            rows.append({"year": year, "end": end, "values": [values[group.key] for group in groups],
                         "total": sum(values.values(), ZERO)})
        return groups, rows


def _nice_step(span):
    rough = span / 4
    power = Decimal(10) ** (len(str(int(rough))) - 1) if rough >= 1 else Decimal(1)
    for factor in (1, 2, Decimal("2.5"), 5, 10):
        if factor * power >= rough:
            return factor * power
    return 10 * power


def chart_entries(position, additional_purchases):
    """Private, current cost basis and dated markers, independent of price history."""
    asset = position.asset
    price = asset.entry_price
    if price is None and asset.entry_total is not None and position.quantity and position.quantity > 0:
        price = asset.entry_total / position.quantity
    markers = []
    if asset.entry_date:
        markers.append((asset.entry_date, "Einstand", asset.entry_date_status))
    for purchase in additional_purchases:
        if purchase.date:
            markers.append((purchase.date, "Nachkauf", purchase.date_status))
    dated = {day for day, _, _ in markers}
    for day in asset.transactions.filter(kind=Transaction.Kind.DEPOSIT).values_list("date", flat=True):
        if day not in dated:
            markers.append((day, "Einzahlung/Kauf", "booked"))
            dated.add(day)
    return {
        "price": price,
        "estimated": asset.entry_estimated,
        "entry": asset.entry_date,
        "markers": [{"date": day, "label": label, "status": status}
                    for day, label, status in sorted(markers, key=lambda item: item[0])],
    }


def chart(points, width=720, height=260):
    """Koordinaten für ein serverseitig gerendertes SVG-Liniendiagramm."""
    if len(points) < 2:
        return None
    left, right, top, bottom = 84, 12, 14, 30
    top_value = max(max(point["value"], point["invested"]) for point in points)
    step = _nice_step(max(top_value, Decimal(1)))
    ceiling = step * ((top_value // step) + 1)
    first, last = points[0]["date"].toordinal(), points[-1]["date"].toordinal()
    plot_w, plot_h = width - left - right, height - top - bottom

    def x(day):
        return f"{left + (day.toordinal() - first) / max(last - first, 1) * plot_w:.1f}"

    def y(value):
        return f"{top + plot_h - float(value / ceiling) * plot_h:.1f}"

    def line(key):
        return " ".join(f"{x(point['date'])},{y(point[key])}" for point in points)

    ticks = []
    value = Decimal(0)
    while value <= ceiling:
        ticks.append({"y": y(value), "value": value})
        value += step
    year_ticks, last_x = [], None
    for year in sorted({point["date"].year for point in points}):
        position = float(x(max(date(year, 1, 1), points[0]["date"])))
        if last_x is None or position - last_x >= 70:
            year_ticks.append({"x": f"{position:.1f}", "label": year})
            last_x = position
    return {
        "width": str(width), "height": str(height), "left": str(left), "right": str(width - right),
        "label_x": str(left - 8), "label_y": str(height - 6),
        "value_line": line("value"),
        "invested_line": line("invested") if any(point["invested"] for point in points) else "",
        "y_ticks": ticks, "x_ticks": year_ticks,
    }
