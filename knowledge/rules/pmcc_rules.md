---
id: rules-3-5-pmcc-rules
title: 'Rule 3.5: PMCC short call rules'
source: PRD.md section 3.5 and config/screener_rules.yaml
url: PRD.md#35-pmcc-short-call-rules
kind: rules
level: intermediate
as_of: '2026-11-14'
---

# Rule 3.5 PMCC short call rules

This document is generated from PRD.md section 3.5 and `config/screener_rules.yaml` by `scripts/build_rules_docs.py`; the values below are the ones in force for every screen this app runs.

## Specification (PRD.md section 3.5)

- DTE 30–45, call delta 0.15–0.30, expiry before the LEAPS expiry. (The floor was 0.20 until 2026-11-14: with the safety rule below it paired almost no LEAPS, since a deep in-the-money LEAPS breaks even 5–11% above spot.)
- **Safety rule:** short strike ≥ LEAPS strike + net debit paid for the LEAPS. Reject any pairing that fails.
- **Earnings (W23):** a short call whose expiry falls on or after the next earnings date is excluded, as a put is (`pmcc.exclude_earnings_before_expiry`); so is a short call on a single stock whose earnings date is unknown (`pmcc.exclude_when_earnings_unknown`). Either switch set to false keeps the call with its flag.
- Net delta of the pair = LEAPS delta − short call delta.
- **A PMCC request is filled with pairs (W23).** The per-ticker ranking cap keeps a ticker's paired LEAPS before its unpaired ones when PMCC is requested, and a request for PMCC without LEAPS sizes only LEAPS that have a short call. A sized strategy that was not requested fails suitability (`strategy_not_requested`).

## Values in force (config/screener_rules.yaml)

| Rule | Value in force |
|---|---|
| Short call days to expiry | 30–45 (fallback 21–60) |
| Short call delta | 0.15–0.3 |
| Short call open interest | ≥ 100 |
| Short call bid-ask spread | ≤ 10% of mid |
| Expiry | before the LEAPS expiry |
| Safety rule | short strike ≥ LEAPS strike + net debit paid for the LEAPS (always on) |
| Earnings before the short call's expiry | excluded |
| Earnings date unknown (single stocks) | excluded |
| Net delta | LEAPS delta − short call delta |
