# title-premium-check

Catch wrong basic premium, simultaneous issue, refinance credit and endorsement math in made-up Texas title premium worksheets.

[![Checks](https://github.com/bde-labs/title-premium-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/title-premium-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing
uvx --from git+https://github.com/bde-labs/title-premium-check title-premium-check WORKSHEET.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/title-premium-check
title-premium-check WORKSHEET.json

# Or clone the repository and run the module on the bundled synthetic samples
git clone https://github.com/bde-labs/title-premium-check.git && cd title-premium-check
python3 -B -m title_premium_check samples/clean_2026.json
python3 -B -m title_premium_check samples/bad_simultaneous.json
bash check
```

Output of `python3 -B -m title_premium_check samples/bad_simultaneous.json` (exit code 1):

```text
samples/bad_simultaneous.json basic-premium info: effective 2026-04-10: schedule tx_2026-03-01 (TDI Order 2025-9697 Exhibit A)
samples/bad_simultaneous.json simultaneous info: R-5.B: loans total 420000.00, over the owner amount; the excess is added to the largest loan policy (the rule gives only the total)
samples/bad_simultaneous.json basic-premium info: owner premium: 2262.00 (matches stated)
samples/bad_simultaneous.json simultaneous error: loan premium 1: expected 199.00, stated 100.00
samples/bad_simultaneous.json basic-premium error: total: expected 2461.00, stated 2362.00
files: 1, errors: 2, warnings: 0
```

An offline engineering checker and teaching aid for **made-up** Texas title insurance premium worksheets. It recomputes the promulgated basic premium from two committed rate schedules (September 1, 2019 and March 1, 2026), the simultaneous issue charge (R-5, R-7), the refinance credit (R-8) and a set of endorsement premiums (R-11, R-15, R-16, R-29), and flags a stated premium that does not match. It checks arithmetic against published rules. It does not quote premiums, is not legal or insurance advice, and does not decide the points where the rule text is silent: it reports them. Python 3 standard library only, no network, no files written.

## Use

    python3 -B -m title_premium_check WORKSHEET [WORKSHEET ...]
    bash check

Each file holds one worksheet (see `samples/clean_2026.json`). Money is a decimal string with at most 2 decimals; a float literal, a JSON number where a string is required and any unknown key exit 2. Output is one line per finding, `<file> <check-id> <severity>: <message>`, then `files: N, errors: X, warnings: W`. Exit 0 with no `error`, 1 with at least one `error`, 2 for bad input or usage.

## Schedules

`title_premium_check/schedules/tx_2019-09-01.json` (TDI Order 2019-5980) and `title_premium_check/schedules/tx_2026-03-01.json` (Order 2025-9697, Exhibit A, effective March 1, 2026) hold the 151 table rows ($25,000 to $100,000 in $500 steps, "up to and including"), the minimum and the seven tiers (subtract, multiply by, add). The `effective_date` picks the schedule: before 2026-03-01 is 2019, and a date from 2025-07-01 gets `info: 10% order enjoined, 2019 rates apply`. Dates before 2019-09-01 exit 2. Above $100,000 the product is rounded to a dollar before the add.

## Open facts and the choices made here

- A tie (a product ending in exactly .5) has no stated direction. With `tie_rule` `report` (default) both readings are computed, a `warn` shows both values, and a stated value equal to either is accepted; `half_up` and `half_even` pick one.
- R-8 at exactly eight years is covered by neither the 25 percent band nor the text after eight years: both credits are accepted with a `warn`. Anniversaries are counted in whole months with the day clamped to the month end (a Feb 29 policy date).
- A credit or endorsement percentage is kept to the cent (half up); R-8 prints an `info` when the credit is not a whole dollar.
- The R-8 credit uses the schedule of the effective date. A policy dated before 2026-03-01 but issued after is keyed on `effective_date` only.
- With several simultaneous loan policies over the owner amount (R-5.B) the rule gives only the total; the excess is placed on the largest loan policy.
- R-1: a refinance credit together with a simultaneous loan policy is an `error` (`rule-stacking`).
- R-16 has a $20 floor on residential owner policies only; T-19 and T-19.1 have a $50 floor; T-3-assignment and T-38 are the minimum plus 100 or 25 for each extra 12-month period, capped at half of the basic premium of the loan.

## Contributing

Bug reports and ideas are welcome. Open an issue at https://github.com/bde-labs/title-premium-check/issues or start a thread at https://github.com/bde-labs/title-premium-check/discussions. Run `bash check` before you send a pull request.
