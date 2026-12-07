from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from .model import Finding, Worksheet
from .rules import ENJOINED_FROM, NEW_START, Result, Schedule, compute, fmt, pick_schedule, refi_options

KIND_CHECK: Dict[str, str] = {"single": "basic-premium", "simul": "simultaneous", "sub": "simultaneous", "refi": "refi-credit"}


def variants(ws: Worksheet) -> List[Result]:
    s = pick_schedule(ws.effective)
    rules = ["half_up", "half_even"] if ws.tie_rule == "report" else [ws.tie_rule]
    gaps = len(refi_options(ws.refi.prior, ws.effective)) if ws.refi else 1
    return [compute(ws, s, r, g) for r in rules for g in range(gaps)]


def line_check(label: str, check: str, accepted: List[Decimal], stated: Optional[Decimal], ws: Worksheet, out: List[Finding]) -> None:
    values = sorted(set(accepted))
    shown = " or ".join(fmt(v) for v in values)
    if stated is not None and stated not in values:
        out.append(Finding(check, "error", "%s: expected %s, stated %s" % (label, shown, fmt(stated))))
    elif len(values) > 1:
        verb = "tie_rule report" if ws.tie_rule == "report" and ws.refi is None else "ambiguous rule text"
        out.append(Finding(check, "warn", "%s: two values are possible (%s): %s%s" % (label, verb, shown, "" if stated is None else "; stated " + fmt(stated) + " is one of them")))
    else:
        out.append(Finding(check, "info", "%s: %s%s" % (label, shown, "" if stated is None else " (matches stated)")))


def evaluate(ws: Worksheet) -> List[Finding]:
    s: Schedule = pick_schedule(ws.effective)
    out: List[Finding] = []
    note = "effective %s: schedule %s (%s)" % (ws.effective.isoformat(), s.name, s.order)
    out.append(Finding("basic-premium", "info", note))
    if ENJOINED_FROM <= ws.effective < NEW_START:
        out.append(Finding("basic-premium", "info", "10% order enjoined, 2019 rates apply"))
    if ws.refi is not None and any(x.simultaneous for x in ws.loans):
        out.append(Finding("rule-stacking", "error", "R-1: refinance credit (R-8) and simultaneous issue (R-5) cannot both reduce a loan policy; one Basic Rate is charged on the largest amount"))
    runs = variants(ws)
    first = runs[0]
    out.extend(first.notes)
    if ws.refi is not None:
        if len(refi_options(ws.refi.prior, ws.effective)) > 1:
            out.append(Finding("refi-credit", "warn", "R-8 gap: exactly eight years is in neither the 25 percent band nor the after eight years text; both readings are accepted"))
        if ws.refi.prior.month == 2 and ws.refi.prior.day == 29:
            out.append(Finding("refi-credit", "info", "a Feb 29 policy date has its anniversary counted on the last day of February"))
    if first.owner is not None:
        kind = "simultaneous" if ws.owner is not None and ws.owner.installment else "basic-premium"
        line_check("owner premium", kind, [r.owner or Decimal(0) for r in runs], ws.stated.owner, ws, out)
    for i in range(len(ws.loans)):
        line_check("loan premium %d" % (i + 1), KIND_CHECK[first.kinds[i]], [r.loans[i] for r in runs], None if ws.stated.loans is None else ws.stated.loans[i], ws, out)
    for e in ws.ends:
        line_check("endorsement %s" % e.key, "endorsements", [r.ends[e.key] for r in runs], ws.stated.ends.get(e.key), ws, out)
    line_check("total", "basic-premium", [r.total for r in runs], ws.stated.total, ws, out)
    return out
