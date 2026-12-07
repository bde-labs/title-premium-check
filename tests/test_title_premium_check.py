import contextlib
import copy
import io
import json
import os
import unittest
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List

from title_premium_check.checks import evaluate
from title_premium_check.cli import main
from title_premium_check.model import InputError, Worksheet, load_worksheet
from title_premium_check.rules import add_months, basic, load_schedule, pick_schedule

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S26 = load_schedule("tx_2026-03-01")
S19 = load_schedule("tx_2019-09-01")


def sample(name: str) -> Dict[str, Any]:
    with open(os.path.join(ROOT, "samples", name), "rb") as fh:
        data: Dict[str, Any] = json.loads(fh.read().decode("utf-8"))
    return data


def build(o: Dict[str, Any]) -> Worksheet:
    return load_worksheet(json.dumps(o).encode("utf-8"))


def lines(o: Dict[str, Any]) -> List[str]:
    return [f.line("x") for f in evaluate(build(o))]


def has(out: List[str], text: str) -> bool:
    return any(text in x for x in out)


def owner_only(amount: str, **changes: Any) -> Dict[str, Any]:
    o: Dict[str, Any] = {"effective_date": "2026-06-01", "land": "residential", "owner_policy": {"amount": amount}, "loan_policies": [], "stated": {}}
    o.update(changes)
    return o


def refi(new: str, prior: str, effective: str = "2026-09-15", stated: str = "") -> Dict[str, Any]:
    o: Dict[str, Any] = {"effective_date": effective, "land": "residential", "loan_policies": [{"amount": new, "simultaneous": False}], "stated": {}}
    o["refinance"] = {"prior_policy_date": prior, "prior_original_amount": "320000", "payoff_balance": "305123"}
    if stated:
        o["stated"] = {"loan_premiums": [stated]}
    return o


def pair(owner: str, loan: str, **loan_changes: Any) -> Dict[str, Any]:
    o = owner_only(owner)
    o["loan_policies"] = [dict({"amount": loan, "simultaneous": True}, **loan_changes)]
    return o


def ends(form: str, policy: str = "loan", amount: str = "360000", **more: Any) -> Dict[str, Any]:
    o = pair("400000", amount)
    o["endorsements"] = [dict({"form": form, "policy": policy}, **more)]
    return o


def end_values(o: Dict[str, Any]) -> List[str]:
    return [x for x in lines(o) if " endorsements " in x]


class TitlePremiumTests(unittest.TestCase):
    def test_schedule_data(self) -> None:
        for s, low, top in ((S26, 308, 780), (S19, 328, 832)):
            self.assertEqual(len(s.rows), 151)
            self.assertEqual((s.minimum, s.rows[0], s.rows[-1]), (Decimal(low), Decimal(low), Decimal(top)))
            self.assertEqual(s.rows, sorted(s.rows))
            self.assertEqual(len(s.tiers), 7)
            self.assertEqual(s.tiers[0][0], Decimal(100000))
            self.assertEqual(s.tiers[0][2], s.rows[-1])
            for (b0, r0, a0), (b1, r1, a1) in zip(s.tiers, s.tiers[1:]):
                self.assertEqual(a0 + r0 * (b1 - b0), a1)
        for new, old in zip(S26.rows, S19.rows):
            self.assertEqual((old * Decimal("0.938")).quantize(Decimal(1), ROUND_HALF_UP), new)
        self.assertEqual(pick_schedule(date(2026, 2, 28)).name, "tx_2019-09-01")
        self.assertEqual(pick_schedule(date(2026, 3, 1)).name, "tx_2026-03-01")
        with self.assertRaises(InputError):
            pick_schedule(date(2019, 8, 31))

    def test_basic_examples_2026(self) -> None:
        cases = (("268500", 1612), ("4826600", 20762), ("10902800", 41240), ("17295100", 60428), ("39351800", 99289), ("75300200", 147153), ("151250300", 238466))
        for amount, premium in cases:
            self.assertEqual(basic(Decimal(amount), S26, "half_up"), Decimal(premium))
        for amount, premium in (("1", 308), ("25000", 308), ("25001", 310), ("100000", 780), ("100001", 780), ("1000000", 5226), ("1000001", 5226)):
            self.assertEqual(basic(Decimal(amount), S26, "half_up"), Decimal(premium))

    def test_basic_examples_2019(self) -> None:
        cases = (("268500", 1720), ("4826600", 22144), ("10902800", 43968), ("17295100", 64425), ("39351800", 105810), ("75300200", 156909), ("151250300", 254545))
        for amount, premium in cases:
            self.assertEqual(basic(Decimal(amount), S19, "half_up"), Decimal(premium))
        old = owner_only("268500", effective_date="2025-09-01")
        self.assertTrue(has(lines(old), "10% order enjoined, 2019 rates apply"))
        self.assertFalse(has(lines(owner_only("268500")), "enjoined"))

    def test_rounding_tie(self) -> None:
        self.assertEqual(basic(Decimal("175000"), S26, "half_up"), Decimal(1151))
        self.assertEqual(basic(Decimal("175000"), S26, "half_even"), Decimal(1150))
        self.assertEqual(basic(Decimal("125000"), S26, "half_up"), basic(Decimal("125000"), S26, "half_even"))
        for x in range(175000, 1000000, 100000):
            self.assertEqual(basic(Decimal(x), S26, "half_up") - basic(Decimal(x), S26, "half_even"), 1)
        out = lines(owner_only("175000"))
        self.assertTrue(has(out, "warn: owner premium: two values are possible (tie_rule report): 1150.00 or 1151.00"))
        self.assertFalse(has(lines(owner_only("125000")), "warn"))
        up = owner_only("175000", tie_rule="half_up", stated={"owner_premium": "1150.00"})
        self.assertTrue(has(lines(up), "error: owner premium: expected 1151.00, stated 1150.00"))
        even = owner_only("175000", tie_rule="half_even", stated={"owner_premium": "1150.00"})
        self.assertFalse(has(lines(even), "error"))
        wrong = owner_only("175000", stated={"owner_premium": "1149.00"})
        self.assertTrue(has(lines(wrong), "error: owner premium: expected 1150.00 or 1151.00, stated 1149.00"))

    def test_simultaneous(self) -> None:
        self.assertTrue(has(lines(pair("400000", "360000")), "simultaneous info: loan premium 1: 100.00"))
        b = lines(pair("400000", "420000"))
        self.assertTrue(has(b, "R-5.B"))
        self.assertTrue(has(b, "loan premium 1: 199.00"))
        self.assertTrue(has(b, "total: 2461.00"))
        installment = pair("400000", "400000")
        installment["owner_policy"]["installment"] = True
        e = lines(installment)
        self.assertTrue(has(e, "R-5.E"))
        self.assertTrue(has(e, "loan premium 1: 2262.00"))
        self.assertTrue(has(e, "owner premium: 100.00"))
        bigger = pair("500000", "300000")
        bigger["owner_policy"]["installment"] = True
        self.assertTrue(has(lines(bigger), "owner premium: 1088.00"))
        far = pair("1500000", "1000000", days_after_owner=60)
        far["land"] = "other"
        self.assertTrue(has(lines(far), "R-5.F"))
        self.assertTrue(has(lines(far), "loan premium 1: 100.00"))
        late = copy.deepcopy(far)
        late["loan_policies"][0]["days_after_owner"] = 91
        self.assertTrue(has(lines(late), "warn: R-5 conditions not met for loan policy 1"))
        self.assertTrue(has(lines(pair("400000", "360000", days_after_owner=1)), "R-5 conditions not met"))
        sub = pair("400000", "300000")
        sub["loan_policies"].append({"amount": "60000", "simultaneous": False, "subordinate": True})
        s = lines(sub)
        self.assertTrue(has(s, "R-7"))
        self.assertTrue(has(s, "loan premium 2: 5.00"))
        two = pair("400000", "300000")
        two["loan_policies"].append({"amount": "200000", "simultaneous": True})
        t = lines(two)
        self.assertTrue(has(t, "loan premium 1: 594.00"))
        self.assertTrue(has(t, "loan premium 2: 100.00"))
        bad = pair("400000", "420000")
        bad["stated"] = {"loan_premiums": ["100.00"]}
        self.assertTrue(has(lines(bad), "error: loan premium 1: expected 199.00, stated 100.00"))

    def test_refi_credit(self) -> None:
        out = lines(refi("310000", "2023-01-15", stated="920.50"))
        self.assertTrue(has(out, "R-8: credit 896.50"))
        self.assertTrue(has(out, "loan premium 1: 920.50 (matches stated)"))
        self.assertTrue(has(out, "info: a credit that is not a whole dollar"))
        self.assertTrue(has(lines(refi("310000", "2023-01-15", stated="1817.00")), "error: loan premium 1: expected 920.50"))
        five = lines(refi("310000", "2021-09-15"))
        self.assertTrue(has(five, "R-8: credit 448.25"))
        self.assertTrue(has(five, "loan premium 1: 1368.75"))
        self.assertTrue(has(lines(refi("310000", "2022-09-14")), "R-8: credit 448.25"))
        self.assertTrue(has(lines(refi("310000", "2022-09-16")), "R-8: credit 896.50"))
        self.assertTrue(has(lines(refi("310000", "2018-09-14")), "R-8: credit 0.00"))
        low = refi("25000", "2026-01-01", "2026-06-01")
        low["refinance"]["payoff_balance"] = "400000"
        low["refinance"]["prior_original_amount"] = "400000"
        self.assertTrue(has(lines(low), "loan premium 1: 308.00"))
        many = refi("310000", "2023-01-15")
        many["loan_policies"].append({"amount": "320000", "simultaneous": False})
        m = lines(many)
        self.assertTrue(has(m, "credit 896.50 on loan policy 2 (the largest)"))
        self.assertTrue(has(m, "loan premium 1: 1817.00"))
        self.assertTrue(has(m, "loan premium 2: 970.50"))
        self.assertEqual(add_months(date(2024, 2, 29), 12), date(2025, 2, 28))

    def test_refi_eight_year_gap(self) -> None:
        out = lines(refi("310000", "2018-09-15", stated="1368.75"))
        self.assertTrue(has(out, "warn: R-8 gap"))
        self.assertTrue(has(out, "warn: loan premium 1: two values are possible (ambiguous rule text): 1368.75 or 1817.00; stated 1368.75 is one of them"))
        self.assertFalse(has(out, "error"))
        self.assertFalse(has(lines(refi("310000", "2018-09-15", stated="1817.00")), "error"))
        self.assertTrue(has(lines(refi("310000", "2018-09-15", stated="1000.00")), "error: loan premium 1: expected 1368.75 or 1817.00"))
        self.assertFalse(has(lines(refi("310000", "2018-09-16")), "R-8 gap"))
        leap = lines(refi("310000", "2020-02-29", "2028-02-29"))
        self.assertTrue(has(leap, "info: a Feb 29 policy date"))
        self.assertTrue(has(leap, "R-8 gap"))

    def test_endorsements(self) -> None:
        self.assertEqual(end_values(ends("T-19"))[0].split("endorsement T-19: ")[1], "103.20")
        owner = ends("T-19.1", "owner", "400000")
        self.assertTrue(has(end_values(owner), "T-19.1: 226.20"))
        owner["endorsements"].append({"form": "R-16", "policy": "owner"})
        both = end_values(owner)
        self.assertTrue(has(both, "T-19.1: 113.10"))
        self.assertTrue(has(both, "R-16: 113.10"))
        other = ends("T-19.1", "owner")
        other["land"] = "other"
        self.assertTrue(has(end_values(other), "T-19.1: 339.30"))
        other["endorsements"].append({"form": "R-16", "policy": "owner"})
        self.assertTrue(has(end_values(other), "T-19.1: 226.20"))
        self.assertTrue(has(end_values(other), "R-16: 339.30"))
        small = ends("T-19", amount="30000")
        self.assertTrue(has(end_values(small), "T-19: 50.00"))
        small_owner = owner_only("30000")
        small_owner["endorsements"] = [{"form": "R-16", "policy": "owner"}]
        self.assertTrue(has(end_values(small_owner), "R-16: 20.00"))
        self.assertTrue(has(end_values(ends("R-16")), "R-16: 0.00"))
        self.assertTrue(has(end_values(ends("T-3-assignment", years_since_policy="2.5")), "T-3-assignment: 508.00"))
        self.assertTrue(has(end_values(ends("T-3-assignment", years_since_policy="1.01")), "T-3-assignment: 408.00"))
        self.assertTrue(has(end_values(ends("T-3-assignment", years_since_policy="30")), "T-3-assignment: 1032.00"))
        self.assertTrue(has(end_values(ends("T-38", years_since_policy="2.5")), "T-38: 358.00"))
        self.assertTrue(has(end_values(ends("down-date")), "down-date: 50.00"))
        old = ends("T-3-assignment", years_since_policy="0")
        old["effective_date"] = "2026-02-01"
        self.assertTrue(has(end_values(old), "T-3-assignment: 328.00"))
        stated = ends("T-19")
        stated["stated"] = {"endorsement_premiums": {"T-19": "100.00"}}
        self.assertTrue(has(lines(stated), "error: endorsement T-19: expected 103.20, stated 100.00"))
        for bad in ({"form": "T-19", "policy": "owner"}, {"form": "T-3-assignment", "policy": "loan"}, {"form": "T-99", "policy": "loan"}, {"form": "T-19", "policy": "loan", "years_since_policy": "1"}):
            broken = pair("400000", "360000")
            broken["endorsements"] = [bad]
            with self.assertRaises(InputError):
                build(broken)
        dup = ends("T-19")
        dup["endorsements"].append({"form": "T-19", "policy": "loan"})
        with self.assertRaises(InputError):
            build(dup)

    def test_rule_stacking(self) -> None:
        out = lines(sample("stacked.json"))
        self.assertTrue(has(out, "rule-stacking error: R-1"))
        self.assertFalse(has(lines(sample("clean_2026.json")), "rule-stacking"))
        self.assertFalse(has(lines(sample("clean_2026.json")), "error"))

    def test_cli_exit_codes(self) -> None:
        def run(args: List[str]) -> List[Any]:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(args)
            return [code, out.getvalue(), err.getvalue()]

        def path(name: str) -> str:
            return os.path.join(ROOT, "samples", name)

        clean = run([path("clean_2026.json")])
        self.assertEqual(clean[0], 0)
        self.assertTrue(clean[1].endswith("files: 1, errors: 0, warnings: 0" + chr(10)))
        self.assertEqual(run([path("bad_simultaneous.json")])[0], 1)
        both = run([path("clean_2026.json"), path("bad_simultaneous.json")])
        self.assertEqual(both[0], 1)
        self.assertIn("files: 2, errors: 2, warnings: 0", both[1])
        for args in ([], [""], ["--bogus"], [path("float.json")], [path("missing.json")]):
            result = run(args)
            self.assertEqual(result[0], 2)
            self.assertEqual(result[1], "")
            self.assertTrue(result[2].startswith("error: "))
        for name in os.listdir(os.path.join(ROOT, "samples")):
            if name != "float.json":
                self.assertTrue(all(32 <= ord(c) < 127 or c == chr(10) for c in run([path(name)])[1]))
        for bad in ({"land": "farm"}, {"tie_rule": "up"}, {"extra": 1}, {"effective_date": "2026-02-30"}, {"effective_date": "2019-08-31"}, {"loan_policies": [{"amount": "0", "simultaneous": False}]},
                    {"owner_policy": {"amount": "1.234"}}, {"owner_policy": {"amount": 5}}, {"stated": {"loan_premiums": ["1"]}}, {"loan_policies": [{"amount": "1", "simultaneous": True}], "owner_policy": None}):
            o = owner_only("100000")
            o.update(bad)
            with self.assertRaises(InputError):
                evaluate(build(o))
        with self.assertRaises(InputError):
            load_worksheet(b"[1]")
        with self.assertRaises(InputError):
            load_worksheet(b"NaN")
        with self.assertRaises(InputError):
            load_worksheet(b"x" * 1000001)


if __name__ == "__main__":
    unittest.main()
