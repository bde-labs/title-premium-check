"""Texas title premium rules as data and arithmetic.

Sources (public Texas Department of Insurance pages, restated as numbers):
basic premium tables and tiers: TDI Order 2019-5980 and Order 2025-9697 Exhibit A;
rate rules R-1, R-5, R-7, R-8, R-11, R-15, R-16 and R-29 of the Basic Manual, Section III.
"""
import json
import os
from calendar import monthrange
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from typing import Dict, List, NamedTuple, Optional, Tuple

from .model import FLAT_FEES, Endorsement, Finding, InputError, Worksheet

ROOT = os.path.dirname(os.path.abspath(__file__))
NEW_START = date(2026, 3, 1)
OLD_START = date(2019, 9, 1)
ENJOINED_FROM = date(2025, 7, 1)
CENT = Decimal("0.01")
HUNDRED = Decimal(100)
HALF = Decimal("0.5")


class Schedule(NamedTuple):
    name: str
    order: str
    minimum: Decimal
    rows: List[Decimal]
    tiers: List[Tuple[Decimal, Decimal, Decimal]]


class Result(NamedTuple):
    owner: Optional[Decimal]
    loans: List[Decimal]
    kinds: List[str]
    ends: Dict[str, Decimal]
    total: Decimal
    notes: List[Finding]


_CACHE: Dict[str, Schedule] = {}


def load_schedule(name: str) -> Schedule:
    if name not in _CACHE:
        with open(os.path.join(ROOT, "schedules", name + ".json"), "rb") as fh:
            raw = json.loads(fh.read().decode("utf-8"))
        tiers = [(Decimal(a), Decimal(b), Decimal(c)) for a, b, c in raw["tiers"]]
        _CACHE[name] = Schedule(raw["schedule"], raw["order"], Decimal(raw["minimum"]), [Decimal(v) for v in raw["rows"]], tiers)
    return _CACHE[name]


def pick_schedule(effective: date) -> Schedule:
    if effective < OLD_START:
        raise InputError("no schedule is committed for dates before 2019-09-01")
    return load_schedule("tx_2026-03-01" if effective >= NEW_START else "tx_2019-09-01")


def fmt(value: Decimal) -> str:
    return format(value.quantize(CENT, ROUND_HALF_UP), "f")


def cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def basic(amount: Decimal, s: Schedule, rule: str) -> Decimal:
    """Basic premium of one policy: table up to 100,000, tier formula above."""
    if amount <= 25000:
        return s.minimum
    if amount <= 100000:
        return s.rows[int(((amount - 25000) / 500).to_integral_value(ROUND_CEILING))]
    base, rate, add = [t for t in s.tiers if amount > t[0]][-1]
    mode = ROUND_HALF_UP if rule == "half_up" else ROUND_HALF_EVEN
    return ((amount - base) * rate).quantize(Decimal(1), mode) + add


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, m + 1, min(d.day, monthrange(y, m + 1)[1]))


def refi_options(prior: date, effective: date) -> List[Decimal]:
    """Credit shares for R-8; exactly eight years is a gap in the rule text and gives two readings."""
    if effective <= add_months(prior, 48):
        return [HALF]
    if effective < add_months(prior, 96):
        return [Decimal("0.25")]
    return [Decimal("0.25"), Decimal(0)] if effective == add_months(prior, 96) else [Decimal(0)]


def periods(years: Decimal) -> int:
    """Additional full or partial 12-month periods after the first year."""
    return max(0, int(years.to_integral_value(ROUND_CEILING)) - 1)


def endorsement_premium(e: Endorsement, ws: Worksheet, s: Schedule, rule: str) -> Decimal:
    residential = ws.land == "residential"
    amount = ws.owner.amount if e.policy == "owner" and ws.owner else ws.loans[e.loan_index].amount
    if e.form in FLAT_FEES:
        return Decimal(FLAT_FEES[e.form])
    if e.form == "down-date":
        return Decimal(50 if residential else 100)
    if e.form in ("T-3-assignment", "T-38") and e.years is not None:
        step = Decimal(100 if e.form == "T-3-assignment" else 25)
        return min(s.minimum + step * periods(e.years), cents(basic(amount, s, rule) / 2))
    if e.form == "R-16":
        if e.policy == "loan":
            return Decimal(0)
        share = Decimal("0.05") if residential else Decimal("0.15")
        return max(cents(basic(amount, s, rule) * share), Decimal(20) if residential else Decimal(0))
    if e.form == "T-19":
        return max(cents(basic(amount, s, rule) * (Decimal("0.05") if residential else Decimal("0.10"))), Decimal(50))
    with_survey = any(x.form == "R-16" and x.policy == "owner" for x in ws.ends)
    share = Decimal("0.05" if with_survey else "0.10") if residential else Decimal("0.10" if with_survey else "0.15")
    return max(cents(basic(amount, s, rule) * share), Decimal(50))


def compute(ws: Worksheet, s: Schedule, rule: str, gap: int) -> Result:
    notes: List[Finding] = []
    n = len(ws.loans)
    owner_premium: Optional[Decimal] = basic(ws.owner.amount, s, rule) if ws.owner else None
    loans = [Decimal(0)] * n
    kinds = ["single"] * n
    first = [i for i in range(n) if not ws.loans[i].subordinate]
    amounts = [x.amount for x in ws.loans]
    for i in range(n):
        if ws.loans[i].subordinate:
            loans[i], kinds[i] = Decimal(5), "sub"
    if first and len(first) < n:
        amounts[first[0]] += sum((x.amount for x in ws.loans if x.subordinate), Decimal(0))
        notes.append(Finding("simultaneous", "info", "R-7: the first lien is priced on the combined liens; each subordinate lien is 5.00"))
    # R-5 simultaneous issue
    simul: List[int] = []
    if ws.owner is not None:
        far = ws.land == "other" and ws.owner.amount >= 1000000
        for i in first:
            x = ws.loans[i]
            if not x.simultaneous:
                continue
            if x.days_after_owner <= (90 if far else 0) and x.same_underwriter:
                simul.append(i)
            else:
                notes.append(Finding("simultaneous", "warn", "R-5 conditions not met for loan policy %d (days_after_owner %d, same_underwriter %s); priced as a single issue" % (i + 1, x.days_after_owner, "true" if x.same_underwriter else "false")))
    if simul and ws.owner is not None and owner_premium is not None:
        total = sum((amounts[i] for i in simul), Decimal(0))
        if ws.owner.installment:
            loans[simul[0]], kinds[simul[0]] = basic(total, s, rule), "simul"
            owner_premium = HUNDRED if ws.owner.amount <= total else owner_premium + HUNDRED - loans[simul[0]]
            notes.append(Finding("simultaneous", "info", "R-5.E: installment owner policy; the loan policy is at the basic rate"))
        elif total <= ws.owner.amount:
            for i in simul:
                loans[i], kinds[i] = HUNDRED, "simul"
            notes.append(Finding("simultaneous", "info", "R-5.A: loans total %s, not over the owner amount; each loan policy is 100.00" % fmt(total)))
        else:
            big = max(simul, key=lambda i: amounts[i])
            for i in simul:
                loans[i], kinds[i] = HUNDRED, "simul"
            loans[big] += basic(total, s, rule) - owner_premium
            notes.append(Finding("simultaneous", "info", "R-5.B: loans total %s, over the owner amount; the excess is added to the largest loan policy (the rule gives only the total)" % fmt(total)))
        if ws.owner.amount >= 1000000 and ws.land == "other" and any(ws.loans[i].days_after_owner > 0 for i in simul):
            notes.append(Finding("simultaneous", "info", "R-5.F: non-residential owner policy of 1,000,000 or more; loan policies issued within 90 days by the same underwriter"))
    rest = [i for i in first if i not in simul]
    for i in rest:
        loans[i] = basic(amounts[i], s, rule)
    # R-8 refinance credit goes to the largest single-issue loan policy
    if ws.refi is not None and rest:
        big = max(rest, key=lambda i: amounts[i])
        share = refi_options(ws.refi.prior, ws.effective)[min(gap, len(refi_options(ws.refi.prior, ws.effective)) - 1)]
        credit = basic(min(ws.refi.payoff, ws.refi.original), s, rule) * share
        loans[big], kinds[big] = max(s.minimum, loans[big] - credit), "refi"
        notes.append(Finding("refi-credit", "info", "R-8: credit %s on loan policy %d (the largest), %s of the basic premium on the lesser of payoff and original amount" % (fmt(credit), big + 1, format((share * 100).normalize(), "f") + "%")))
        if credit != credit.to_integral_value():
            notes.append(Finding("refi-credit", "info", "a credit that is not a whole dollar is kept to the cent; the rule does not say how to round it"))
    ends = {e.key: endorsement_premium(e, ws, s, rule) for e in ws.ends}
    total_all = (owner_premium or Decimal(0)) + sum(loans, Decimal(0)) + sum(ends.values(), Decimal(0))
    return Result(owner_premium, loans, kinds, ends, total_all, notes)
