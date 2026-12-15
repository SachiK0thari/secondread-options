---
id: qualified-covered-calls
title: "Qualified covered calls and the straddle rules: when a short call touches the shares' holding period"
source: "26 U.S.C. §1092 (straddles), including §1092(c)(4) qualified covered call options and §1092(f); IRS Publication 550, chapter 4, Straddles"
url: https://www.law.cornell.edu/uscode/text/26/1092
kind: tax
level: advanced
as_of: 2026-11-16
---

# Qualified covered calls and the straddle rules: when a short call touches the shares' holding period

Writing a call against shares you own looks like one position, but the tax code sees two that offset each other, governed by the **straddle rules** in section 1092 of the Internal Revenue Code. They can defer losses and wipe out or suspend holding periods. An exception exists for ordinary covered calls, the **qualified covered call** (QCC), but it has conditions and does not fit every structure this app screens. This is education, not tax advice; rules change and individual situations differ, so confirm with a tax professional or the IRS publication cited.

## What the straddle rules do

A **straddle**, in the section 1092 sense, is a set of offsetting positions in actively traded personal property, where holding one position substantially reduces the risk of loss on the other. The **loss deferral rule** (section 1092(a)) says a loss on one leg is deductible only to the extent it exceeds the unrecognised gain in the offsetting leg at year-end; the rest is deferred to the next year, where the same test applies. The **holding period rule** (Treas. Reg. § 1.1092(b)-2T(a)) says that a position not held for more than one year before the straddle began loses its holding period: the clock is eliminated, not paused, and begins again only when no offsetting position is open. A position held for more than one straddle-free year keeps its holding period, but a loss on the offsetting short leg is then long-term (paragraph (b)(1)), and loss deferral still applies. Deferred losses go on Form 6781, Part II.

## The qualified covered call exception

Section 1092(c)(4) says a covered call is not a straddle if the call is a qualified covered call: exchange-traded, more than 30 days and at most 12 months to expiration when written, not "deep in the money" under the statute's benchmark-strike schedule, written by a non-dealer, and not part of a larger straddle. Most out-of-the-money calls written 31 to 45 days out on owned shares meet these tests. Publication 550 explains the benchmark test with a worked example. The exception can still switch off at year-end: if the call is closed at a loss in one year, the stock's gain falls in the next, and the stock is not held for 30 more days, section 1092(c)(4)(E) treats the pair as a straddle.

## In-the-money qualified covered calls and the holding period

Section 1092(f) says that if the stock has been held for one year or less and the writer sells an **in-the-money** qualified covered call, the holding period of the stock is suspended for as long as the call is outstanding. This is the one case where "suspended" is the right word: earlier days are kept.

## Relevance to a poor man's covered call

A **poor man's covered call** (PMCC) pairs a long LEAPS call with a short call at a higher strike. The exception needs calls covered by **stock**, so it cannot apply and a PMCC is generally a straddle. The loss deferral rule can catch a loss on a short call bought back while the LEAPS carries an unrecognised gain. A LEAPS not held for more than one year before the first short call loses its holding period, which begins again only when no short call is open. Each new short call written before the LEAPS has a straddle-free year wipes the clock again, so a PMCC rolled into a new 30-45 day call every month may never produce a long-term LEAPS gain.

## What can go wrong

The traps are writing a call with 30 or fewer days to expiry (it fails the QCC test), writing a call deeper in the money than the benchmark allows, and assuming a PMCC is a covered call for tax purposes. Each can turn an expected long-term gain short-term or defer a loss the writer planned to use.

## Where this shows up in SecondRead-Options

The PMCC screener pairs each LEAPS with a 30-45 DTE short call. A call needs at least 31 days to expiry when written to qualify, but that matters only for calls written on shares; a PMCC short call cannot qualify at any DTE. The app does not test the deep-in-the-money benchmark and does not model straddle deferral. The Tax & Accounts page in Learn links to this document for any PMCC candidate.

## Sources

- 26 U.S.C. Section 1092, straddles, including section 1092(c)(4) and section 1092(f): https://www.law.cornell.edu/uscode/text/26/1092
- IRS Publication 550, *Investment Income and Expenses*, chapter 4, "Straddles" and "Qualified covered call options and optioned stock": https://www.irs.gov/publications/p550
- Treas. Reg. § 1.1092(b)-2T(a) and (b)(1), holding period and loss character of a straddle position: https://www.law.cornell.edu/cfr/text/26/1.1092(b)-2T
- IRS Form 6781, Gains and Losses From Section 1256 Contracts and Straddles: https://www.irs.gov/forms-pubs/about-form-6781
