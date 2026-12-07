import json
import string
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, NamedTuple, Optional

MAX_BYTES = 1000000
LANDS = ("residential", "other")
TIE_RULES = ("half_up", "half_even", "report")
FLAT_FEES: Dict[str, str] = {"T-14": "25", "T-16": "25", "T-17": "25", "T-28": "0", "T-31": "20", "T-31.1": "50", "T-33": "20", "T-33.1": "20", "T-35": "50", "T-36": "25", "T-39": "25"}
PERCENT_FORMS = ("T-19", "T-19.1", "R-16", "T-3-assignment", "T-38")
FORMS = tuple(sorted(list(FLAT_FEES) + list(PERCENT_FORMS) + ["down-date"]))
LOAN_ONLY = ("T-19", "T-3-assignment", "T-38")
PERIOD_FORMS = ("T-3-assignment", "T-38")


class InputError(Exception):
    pass


class Finding(NamedTuple):
    check: str
    severity: str
    message: str

    def line(self, name: str) -> str:
        return "%s %s %s: %s" % (name, self.check, self.severity, self.message)


class Owner(NamedTuple):
    amount: Decimal
    installment: bool


class Loan(NamedTuple):
    amount: Decimal
    simultaneous: bool
    subordinate: bool
    days_after_owner: int
    same_underwriter: bool


class Refi(NamedTuple):
    prior: date
    original: Decimal
    payoff: Decimal


class Endorsement(NamedTuple):
    form: str
    policy: str
    key: str
    years: Optional[Decimal]
    loan_index: int


class Stated(NamedTuple):
    owner: Optional[Decimal]
    loans: Optional[List[Decimal]]
    ends: Dict[str, Decimal]
    total: Optional[Decimal]


class Worksheet(NamedTuple):
    effective: date
    land: str
    owner: Optional[Owner]
    loans: List[Loan]
    refi: Optional[Refi]
    ends: List[Endorsement]
    tie_rule: str
    stated: Stated


def _no_float(text: str) -> Any:
    raise InputError("a float literal is not allowed; use a decimal string")


def _no_const(text: str) -> Any:
    raise InputError("invalid JSON constant " + text)


def show(text: str) -> str:
    return "".join(c if 32 <= ord(c) < 127 else "?" for c in text)[:40]


def obj(x: Any, what: str, req: List[str], opt: List[str]) -> Dict[str, Any]:
    if not isinstance(x, dict):
        raise InputError("%s must be an object" % what)
    for k in x:
        if k not in req and k not in opt:
            raise InputError("%s: unknown key %s" % (what, show(str(k))))
    for k in req:
        if k not in x:
            raise InputError("%s: missing key %s" % (what, k))
    return x


def boolean(x: Any, what: str) -> bool:
    if not isinstance(x, bool):
        raise InputError("%s must be true or false" % what)
    return x


def whole(x: Any, what: str, low: int, high: int) -> int:
    if isinstance(x, bool) or not isinstance(x, int) or x < low or x > high:
        raise InputError("%s must be a whole number from %d to %d" % (what, low, high))
    return x


def text(x: Any, what: str, allowed: Any) -> str:
    if not isinstance(x, str) or x not in allowed:
        raise InputError("%s must be one of %s" % (what, ", ".join(allowed)))
    return x


def dec(x: Any, what: str, places: int, zero: bool) -> Decimal:
    if not isinstance(x, str):
        raise InputError("%s must be a decimal string" % what)
    parts = x.split(".")
    ok = 1 <= len(parts) <= 2 and all(p != "" and all(c in string.digits for c in p) for p in parts)
    if not ok or len(parts[0]) > 12 or (len(parts) == 2 and len(parts[1]) > places):
        raise InputError("%s must be a non-negative decimal string with at most %d decimals" % (what, places))
    value = Decimal(x)
    if value == 0 and not zero:
        raise InputError("%s must be greater than 0" % what)
    return value


def day(x: Any, what: str) -> date:
    ok = isinstance(x, str) and len(x) == 10 and x[4] == "-" and x[7] == "-"
    if ok and all(c in string.digits for c in x[:4] + x[5:7] + x[8:]):
        try:
            d = date(int(x[:4]), int(x[5:7]), int(x[8:]))
        except ValueError:
            raise InputError("%s is not a valid date" % what)
        if 2000 <= d.year <= 2100:
            return d
    raise InputError("%s must be a date YYYY-MM-DD from 2000 to 2100" % what)


def parse_owner(x: Any) -> Owner:
    o = obj(x, "owner_policy", ["amount"], ["installment"])
    return Owner(dec(o["amount"], "owner_policy.amount", 2, False), boolean(o.get("installment", False), "owner_policy.installment"))


def parse_loan(x: Any, i: int) -> Loan:
    w = "loan_policies[%d]" % i
    o = obj(x, w, ["amount", "simultaneous"], ["subordinate", "days_after_owner", "same_underwriter"])
    return Loan(dec(o["amount"], w + ".amount", 2, False), boolean(o["simultaneous"], w + ".simultaneous"), boolean(o.get("subordinate", False), w + ".subordinate"),
                whole(o.get("days_after_owner", 0), w + ".days_after_owner", 0, 3650), boolean(o.get("same_underwriter", True), w + ".same_underwriter"))


def parse_end(x: Any, i: int, n_loans: int, has_owner: bool) -> Endorsement:
    w = "endorsements[%d]" % i
    o = obj(x, w, ["form", "policy"], ["id", "years_since_policy", "loan_index"])
    form = text(o["form"], w + ".form", FORMS)
    policy = text(o["policy"], w + ".policy", ("owner", "loan"))
    if (form in LOAN_ONLY and policy != "loan") or (form == "T-19.1" and policy != "owner"):
        raise InputError("%s: %s cannot be on a %s policy" % (w, form, policy))
    key = o.get("id", form)
    if not isinstance(key, str) or not key or len(key) > 20 or any(not 32 < ord(c) < 127 for c in key):
        raise InputError("%s.id must be 1 to 20 printable ASCII characters without spaces" % w)
    years = None
    if form in PERIOD_FORMS:
        if "years_since_policy" not in o:
            raise InputError("%s: %s needs years_since_policy" % (w, form))
        years = dec(o["years_since_policy"], w + ".years_since_policy", 2, True)
        if years > 100:
            raise InputError("%s.years_since_policy is too large" % w)
    elif "years_since_policy" in o:
        raise InputError("%s: years_since_policy only applies to T-3-assignment and T-38" % w)
    index = whole(o.get("loan_index", 0), w + ".loan_index", 0, 19)
    if policy == "loan" and index >= n_loans:
        raise InputError("%s.loan_index has no loan policy" % w)
    if policy == "owner" and not has_owner:
        raise InputError("%s: an owner endorsement needs owner_policy" % w)
    return Endorsement(form, policy, key, years, index)


def parse_stated(x: Any, n_loans: int, keys: List[str]) -> Stated:
    o = obj(x, "stated", [], ["owner_premium", "loan_premiums", "endorsement_premiums", "total"])
    owner = dec(o["owner_premium"], "stated.owner_premium", 2, True) if "owner_premium" in o else None
    loans: Optional[List[Decimal]] = None
    if "loan_premiums" in o:
        raw = o["loan_premiums"]
        if not isinstance(raw, list) or len(raw) != n_loans:
            raise InputError("stated.loan_premiums must list one value per loan policy")
        loans = [dec(v, "stated.loan_premiums", 2, True) for v in raw]
    ends: Dict[str, Decimal] = {}
    if "endorsement_premiums" in o:
        raw_e = obj(o["endorsement_premiums"], "stated.endorsement_premiums", [], keys)
        ends = {k: dec(v, "stated.endorsement_premiums", 2, True) for k, v in raw_e.items()}
    total = dec(o["total"], "stated.total", 2, True) if "total" in o else None
    return Stated(owner, loans, ends, total)


def load_worksheet(data: bytes) -> Worksheet:
    if len(data) > MAX_BYTES:
        raise InputError("file is larger than %d bytes" % MAX_BYTES)
    try:
        raw = json.loads(data.decode("utf-8"), parse_float=_no_float, parse_constant=_no_const)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise InputError("not valid UTF-8 JSON")
    o = obj(raw, "worksheet", ["effective_date", "land", "loan_policies", "stated"],
            ["owner_policy", "refinance", "endorsements", "tie_rule"])
    owner = parse_owner(o["owner_policy"]) if "owner_policy" in o else None
    raw_loans = o["loan_policies"]
    if not isinstance(raw_loans, list) or len(raw_loans) > 20:
        raise InputError("loan_policies must be a list of at most 20 policies")
    loans = [parse_loan(x, i) for i, x in enumerate(raw_loans)]
    if owner is None and not loans:
        raise InputError("a worksheet needs an owner_policy or a loan policy")
    if owner is None and any(x.simultaneous for x in loans):
        raise InputError("a simultaneous loan policy needs an owner_policy")
    subs = [x for x in loans if x.subordinate]
    if subs and len(loans) - len(subs) != 1:
        raise InputError("subordinate liens need exactly one first lien policy")
    if owner is not None and owner.installment and sum(1 for x in loans if x.simultaneous and not x.subordinate) != 1:
        raise InputError("an installment owner policy needs exactly one simultaneous loan policy")
    refi = None
    if "refinance" in o:
        r = obj(o["refinance"], "refinance", ["prior_policy_date", "prior_original_amount", "payoff_balance"], [])
        refi = Refi(day(r["prior_policy_date"], "refinance.prior_policy_date"), dec(r["prior_original_amount"], "refinance.prior_original_amount", 2, False),
                    dec(r["payoff_balance"], "refinance.payoff_balance", 2, False))
    raw_ends = o.get("endorsements", [])
    if not isinstance(raw_ends, list) or len(raw_ends) > 40:
        raise InputError("endorsements must be a list of at most 40 entries")
    ends = [parse_end(x, i, len(loans), owner is not None) for i, x in enumerate(raw_ends)]
    keys = [e.key for e in ends]
    if len(set(keys)) != len(keys):
        raise InputError("endorsement ids must be unique; add an id to repeated forms")
    effective = day(o["effective_date"], "effective_date")
    if refi is not None and refi.prior > effective:
        raise InputError("refinance.prior_policy_date is after effective_date")
    return Worksheet(effective, text(o["land"], "land", LANDS), owner, loans, refi, ends, text(o.get("tie_rule", "report"), "tie_rule", TIE_RULES),
                     parse_stated(o["stated"], len(loans), keys))
