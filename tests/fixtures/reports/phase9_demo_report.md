# OptionsScout AI screening report: run `<run_id>`
_As of 2026-12-11 21:00 UTC · Simulated data, not real quotes · LLM mode fixture · for education only._

> Educational screening tool. Not investment, tax or legal advice. Options involve significant risk, including loss exceeding the premium received on margin. Data may be delayed or inaccurate.

## Profile
**Buying power** $1,000,000 · **Account value** $1,000,000 · **Account** margin · **Risk** balanced · **Strategies** csp, leaps, pmcc · **Max positions** 8

## Regime and allocation
VIX 16.57 (53th percentile, normal), risk-free rate 3.75% (fixture data).

| Bucket | Share | Dollars |
|---|---|---|
| Short puts on margin (naked) | 45% | $450,000 |
| LEAPS / PMCC | 25% | $250,000 |
| Held back (unallocated buying power) | 30% | $300,000 |

- balanced profile baseline: CSP 45%, LEAPS/PMCC 25%, cash reserve 30%.
- VIX 16.57 sits at the 53th percentile of its last year (normal).
- Normal-IV regime: no tilt applied.
- The cash reserve is never reduced by the tilt.

## Trend board (consumer trends)
| Entity | Type | Ticker | Investable | Score | Velocity z | Coverage gap | Evidence | Flags |
|---|---|---|---|---|---|---|---|---|
| CAVA | company | CAVA | yes | 90 | +4.0 | +4.0 | 4 |  |
| On Cloud | brand | ONON | yes | 89 | +4.0 | +4.0 | 4 |  |
| HOKA | brand | DECK | yes | 89 | +4.0 | +2.1 | 4 |  |
| Owala | brand | n/a | no | 87 | +4.0 | +4.0 | 4 | not_investable |
| Crocs | brand | CROX | yes | 86 | +4.0 | +4.0 | 4 |  |
| e.l.f. | brand | ELF | yes | 86 | +4.0 | +3.0 | 4 |  |
| Dutch Bros | company | BROS | yes | 86 | +4.0 | +3.8 | 4 |  |
| Abercrombie | company | ANF | yes | 84 | +4.0 | +3.4 | 4 |  |
| Birkenstock | company | BIRK | yes | 83 | +2.5 | +4.0 | 4 |  |
| Oura Ring | product | n/a | no | 82 | +4.0 | +3.2 | 4 | not_investable |

## Bottleneck board (secondary)
_Secondary signal: re-orders, never adds. Company score = layer score × exposure; a ticker without a row takes the neutral 50 in the ranking. Scores and flags describe the state of a supply constraint; they are not forecasts._

| Layer | Name | Score | Tightness z | Price trend | Deceleration | Supply z | Cross-source | Thesis |
|---|---|---|---|---|---|---|---|---|
| ai_datacenter/power | Power generation and grid equipment | 78 | +4.0 | +0.77 | +0.09 | +0.0 | 0.67 | holding |
| electrification/grid | Grid equipment and transformers | 76 | +3.7 | +0.78 | +0.00 | +0.0 | 0.67 | holding |
| ai_datacenter/memory | DRAM and high-bandwidth memory (HBM) | 55 | +3.4 | +0.39 | +0.00 | +1.2 | 0.33 | holding |
| ai_datacenter/materials | Copper and specialty gases | 35 | +1.1 | +0.28 | +0.23 | -0.1 | 0.00 | holding |
| ai_datacenter/cooling | Liquid cooling and thermal management | 29 | +0.0 | +0.26 | +0.08 | -0.1 | 0.00 | holding |
| electrification/industrial | Industrial electrification and automation | 26 | -0.3 | -0.01 | +0.00 | -0.1 | 0.00 | holding |
| ai_datacenter/networking | Networking, optics and fiber | 19 | -0.5 | +0.22 | +0.54 | -0.3 | 0.00 | holding |
| electrification/battery | Battery materials | 5 | -3.2 | -0.76 | +0.00 | +2.1 | 0.00 | weakening |

| Ticker | Layer | Company score | Exposure | Priced in | Catalyst days | Curated | Flags |
|---|---|---|---|---|---|---|---|
| GEV | ai_datacenter/power | 78 | 1.00 | 0.00 | n/a | no (not on the good-to-own list) | bottleneck_support |
| VST | ai_datacenter/power | 78 | 1.00 | 0.00 | n/a | no (not on the good-to-own list) | bottleneck_support |
| ETN | electrification/grid | 76 | 1.00 | 0.00 | n/a | no (not on the good-to-own list) | bottleneck_support |
| HUBB | electrification/grid | 76 | 1.00 | 0.00 | n/a | no (not on the good-to-own list) | bottleneck_support |
| HON | ai_datacenter/power | 39 | 0.50 | 0.00 | n/a | yes |  |
| MU | ai_datacenter/memory | 37 | 0.68 | 0.53 | n/a | no (not on the good-to-own list) |  |
| PWR | electrification/grid | 33 | 0.44 | 0.00 | n/a | no (not on the good-to-own list) |  |
| VRT | ai_datacenter/cooling | 29 | 1.00 | 0.00 | n/a | no (not on the good-to-own list) |  |
| FCX | ai_datacenter/materials | 27 | 0.76 | 0.22 | n/a | no (not on the good-to-own list) |  |
| SCCO | ai_datacenter/materials | 27 | 0.76 | 0.22 | n/a | no (not on the good-to-own list) |  |
| EMR | electrification/industrial | 23 | 0.88 | 0.00 | n/a | no (not on the good-to-own list) |  |
| ROK | electrification/industrial | 19 | 0.75 | 0.00 | n/a | no (not on the good-to-own list) |  |
| AMAT | ai_datacenter/memory | 14 | 0.26 | 0.53 | n/a | no (not on the good-to-own list) |  |
| LRCX | ai_datacenter/memory | 14 | 0.26 | 0.53 | n/a | no (not on the good-to-own list) |  |
| APD | ai_datacenter/materials | 13 | 0.38 | 0.22 | n/a | no (not on the good-to-own list) |  |

**Thesis monitor and evidence:**
- **ai_datacenter/cooling** (thesis holding): Rack power density is moving data halls from air to liquid cooling faster than thermal-equipment capacity is being added; specialists see backlog and pricing power.
  - `supply_response_z > 1.5` for 1 snapshot(s): holding (observed -0.12)
  - `tightness_z < -1` for 3 snapshot(s): holding (observed 0.00)
  - Synthetic sample: filing HON, 2026-11-07 ([edgar](https://synthetic-sample.invalid/)) · tightening · price. _Unverified third-party text. Not the app's view._
    > Pricing for chillers rose for a fifth straight quarter. Management attributes the increase to liquid cooling rather than input costs.
  - Synthetic sample: filing MSFT, 2026-10-24 ([edgar](https://synthetic-sample.invalid/)) · easing · capacity. _Unverified third-party text. Not the app's view._
    > Availability of rear-door heat exchangers improved and coolant distribution unit was no longer a constraint on our high-density halls during the quarter.
  - Synthetic sample: headline, 2026-10-31 ([news](https://synthetic-sample.invalid/)) · neutral · coverage. _Unverified third-party text. Not the app's view._
    > Explainer: why cooling capacity became the story of the year in building solutions (Grid Weekly)
- **ai_datacenter/materials** (thesis holding): Data centers, grids and electrification all draw on copper and fab gases whose new supply takes the better part of a decade; miners and gas majors see sustained pricing.
  - `price_deceleration > 0.5` for 2 snapshot(s): holding (observed 0.23)
  - `supply_response_z > 1.5` for 1 snapshot(s): holding (observed -0.07)
  - Synthetic sample: filing SCCO, 2026-12-05 ([edgar](https://synthetic-sample.invalid/)) · tightening · lead_time. _Unverified third-party text. Not the app's view._
    > Lead times for copper cathode extended to 64 weeks during the quarter as helium shortage remained the binding constraint on our customers' build schedules.
  - Synthetic sample: headline, 2026-10-14 ([news](https://synthetic-sample.invalid/)) · easing · capacity. _Unverified third-party text. Not the app's view._
    > Copper shortage easing: copper cathode oversupply expected by 2027, analysts say (Semiconductor Daily)
  - Synthetic sample: headline, 2026-12-09 ([news](https://synthetic-sample.invalid/)) · tightening · deal. _Unverified third-party text. Not the app's view._
    > APD signs multi-year electronic specialty gases supply deal amid copper deficit (Power Markets News)
- **ai_datacenter/memory** (thesis holding): Accelerator demand has sold out HBM and tightened commodity DRAM; the three memory makers and their tool suppliers gain volume and price together.
  - `price_deceleration > 0.5` for 2 snapshot(s): holding (observed 0.00)
  - `supply_response_z > 1.5` for 1 snapshot(s): holding (observed 1.20)
  - Synthetic sample: filing AMZN, 2026-12-10 ([edgar](https://synthetic-sample.invalid/)) · tightening · price. _Unverified third-party text. Not the app's view._
    > We paid higher prices for DDR5 modules this year as memory allocation spread to every supplier we use; the increase was absorbed in our capital plan.
  - Synthetic sample: headline, 2026-12-07 ([news](https://synthetic-sample.invalid/)) · easing · capacity. _Unverified third-party text. Not the app's view._
    > HBM capacity easing: deposition tools oversupply expected by 2027, analysts say (Data Hall Report)
  - Synthetic sample: headline, 2026-12-10 ([news](https://synthetic-sample.invalid/)) · tightening · deal. _Unverified third-party text. Not the app's view._
    > LRCX signs multi-year HBM3E stacks supply deal amid DRAM contract price (Grid Weekly)
- **ai_datacenter/networking** (thesis holding): AI clusters need far more optical and switching capacity per server than classic data centers; fiber and switch makers see demand outrun lead times.
  - `price_deceleration > 0.5` for 2 snapshot(s): holding (observed 0.54)
  - `supply_response_z > 1.5` for 1 snapshot(s): holding (observed -0.35)
  - Synthetic sample: filing MSFT, 2026-11-27 ([edgar](https://synthetic-sample.invalid/)) · tightening · lead_time. _Unverified third-party text. Not the app's view._
    > Delivery schedules for 800G transceivers slipped by 22 weeks. fiber optic cable is a limiting factor on the timing of our capital expenditures.
  - Synthetic sample: headline, 2026-12-02 ([news](https://synthetic-sample.invalid/)) · easing · capacity. _Unverified third-party text. Not the app's view._
    > ANET to expand 800G transceivers capacity 30% as switch lead time persists (Grid Weekly)
  - Synthetic sample: headline, 2026-12-11 ([news](https://synthetic-sample.invalid/)) · neutral · coverage. _Unverified third-party text. Not the app's view._
    > Analysts weigh switch lead time impact on networking margins (Semiconductor Daily)
- **ai_datacenter/power** (thesis holding): Data-center power demand is outrunning grid interconnection and gas-turbine supply; equipment makers and fuel suppliers see backlog growth and pricing power.
  - `price_deceleration > 0.5` for 2 snapshot(s): holding (observed 0.09)
  - `supply_response_z > 1.5` for 1 snapshot(s): holding (observed 0.00)
  - `tightness_z < -1` for 3 snapshot(s): holding (observed 4.00)
  - Synthetic sample: filing XOM, 2026-12-11 ([edgar](https://synthetic-sample.invalid/)) · tightening · price. _Unverified third-party text. Not the app's view._
    > We realized higher average selling prices in building technologies as turbine lead time persisted across the industry; backlog grew 30% year over year and now extends into 2027.
  - Synthetic sample: headline, 2026-09-22 ([news](https://synthetic-sample.invalid/)) · easing · capacity. _Unverified third-party text. Not the app's view._
    > New entrant breaks ground on switchgear factory, citing gas turbine backlog (Data Hall Report)
  - Synthetic sample: headline, 2026-11-27 ([news](https://synthetic-sample.invalid/)) · neutral · coverage. _Unverified third-party text. Not the app's view._
    > What turbine lead time means for CVX and its peers (Industrial Monitor)
- **electrification/battery** (**thesis weakening**): Storage and vehicle batteries need lithium, nickel and graphite whose mines and refineries take years to permit and build; a renewed tightening would lift the miners first.
  - `price_trend < 0` for 2 snapshot(s): holding (observed -0.76)
  - `supply_response_z > 1.5` for 1 snapshot(s): tripped since 2026-12-11 (observed 2.05)
  - Synthetic sample: filing GM, 2026-12-11 ([edgar](https://synthetic-sample.invalid/)) · easing · capacity. _Unverified third-party text. Not the app's view._
    > Availability of lithium carbonate improved and lithium carbonate was no longer a constraint on our vehicle programs during the quarter.
  - Synthetic sample: headline, 2026-12-10 ([news](https://synthetic-sample.invalid/)) · easing · capacity. _Unverified third-party text. Not the app's view._
    > New entrant breaks ground on lithium hydroxide factory, citing battery materials shortage (Mining Journal Digest)
  - Synthetic sample: price, 2026-10-01 ([fred](https://synthetic-sample.invalid/)) · fred:PCU3359133591: PCU3359133591: 153.082 on 2026-10-01
- **electrification/grid** (thesis holding): Load growth, renewables interconnection and grid hardening have stretched transformer and switchgear lead times to years; the few domestic makers hold pricing power.
  - `price_deceleration > 0.5` for 2 snapshot(s): holding (observed 0.00)
  - `supply_response_z > 1.5` for 1 snapshot(s): holding (observed 0.00)
  - `tightness_z < -1` for 3 snapshot(s): holding (observed 3.75)
  - Synthetic sample: filing HUBB, 2026-12-11 ([edgar](https://synthetic-sample.invalid/)) · tightening · capacity. _Unverified third-party text. Not the app's view._
    > Our grid solutions facilities operated at full capacity and we were unable to fulfil all orders received; grid equipment backlog continues to limit shipments and we are allocating supply.
  - Synthetic sample: headline, 2026-08-29 ([news](https://synthetic-sample.invalid/)) · easing · capacity. _Unverified third-party text. Not the app's view._
    > ETN announces new substation equipment plant in Virginia to address transformer lead time (Data Hall Report)
  - Synthetic sample: headline, 2026-11-15 ([news](https://synthetic-sample.invalid/)) · tightening · lead_time. _Unverified third-party text. Not the app's view._
    > Distribution transformers lead times stretch to 78 weeks as distribution transformer bites, survey finds (Industrial Monitor)
- **electrification/industrial** (thesis holding): Factories, mines and freight are replacing combustion and manual processes with electric drives and automation; controls makers see multi-year backlogs.
  - `supply_response_z > 1.5` for 1 snapshot(s): holding (observed -0.12)
  - `tightness_z < -1` for 3 snapshot(s): holding (observed -0.25)
  - Synthetic sample: filing ROK, 2026-12-06 ([edgar](https://synthetic-sample.invalid/)) · tightening · price. _Unverified third-party text. Not the app's view._
    > We realized higher average selling prices in industrial automation as electric locomotive persisted across the industry; backlog grew 25% year over year and now extends into 2028.
  - Synthetic sample: filing HON, 2026-10-17 ([edgar](https://synthetic-sample.invalid/)) · easing · capacity. _Unverified third-party text. Not the app's view._
    > Competitors announced additional variable-frequency drives capacity in Mexico, and we see the industrial electrical demand constraint resolving over the next several quarters.
  - Synthetic sample: headline, 2026-11-04 ([news](https://synthetic-sample.invalid/)) · easing · price. _Unverified third-party text. Not the app's view._
    > Variable-frequency drives prices fall as industrial electrical demand unwinds and inventories build (Data Hall Report)

Universe considered: SPY, QQQ, AAPL, CSCO, COST, KO, SBUX, NKE, MRK

## News desk
- **AAPL** (6 headline(s)): Synthetic sample: “Apple earnings preview: services growth in focus before January report” — Simulated Wire, 2026-12-10, earnings, high relevance, sentiment +0.15
- **COST** (6 headline(s)): Synthetic sample: “Costco earnings preview: membership fees in focus before March report” — Simulated Wire, 2026-12-10, earnings, high relevance, sentiment +0.15
- **CSCO** (5 headline(s)): Synthetic sample: “Cisco earnings preview: networking orders seen stable before February report” — Simulated Wire, 2026-12-10, earnings, high relevance, sentiment +0.10
- **KO** (6 headline(s)): Synthetic sample: “Analysts expect steady Coca-Cola earnings ahead of February report” — Simulated Wire, 2026-12-10, earnings, high relevance, sentiment +0.15
- **MRK** (6 headline(s)): Synthetic sample: “Merck earnings preview: analysts expect steady vaccine sales before February report” — Simulated Wire, 2026-12-10, earnings, high relevance, sentiment +0.10
- **NKE** (6 headline(s)): Synthetic sample: “Nike earnings preview: analysts watch inventory ahead of March report” — Simulated Wire, 2026-12-10, earnings, high relevance, sentiment -0.10
- **QQQ** (6 headline(s)): Synthetic sample: “Nasdaq-100 earnings beat estimates as megacaps impress” — Simulated Wire, 2026-12-10, earnings, high relevance, sentiment +0.20
- **SBUX** (6 headline(s)): Synthetic sample: “Starbucks earnings preview: same-store sales in focus before January report” — Simulated Wire, 2026-12-10, earnings, high relevance, sentiment -0.10
- **SPY** (6 headline(s)): Synthetic sample: “S&P 500 earnings season ends with most companies beating estimates” — Simulated Wire, 2026-12-10, earnings, high relevance, sentiment +0.20

_Headlines never change the ranking; they flag what to read before trading._

## Good-to-own quality screen
| Ticker | Name | Sector | Quality | 30d vol | Below 90d high | Why it's on the list |
|---|---|---|---|---|---|---|
| QQQ | Invesco Nasdaq-100 ETF | ETF | 81 | 15% | 1% | Owns the 100 largest Nasdaq companies; very liquid options. |
| KO | Coca-Cola | Consumer Defensive | 78 | 19% | 1% | Global beverage brands; 60+ years of dividend increases. |
| AAPL | Apple | Technology | 74 | 21% | 2% | Huge installed base, large recurring services revenue, consistent buybacks and dividend. |
| SBUX | Starbucks | Consumer Cyclical | 73 | 19% | 3% | Global coffee brand with a 14-year streak of dividend increases. |
| NKE | Nike | Consumer Cyclical | 70 | 21% | 4% | Leading athletic brand with 20+ years of dividend increases. |
| MRK | Merck | Healthcare | 68 | 21% | 5% | Large pharma with a long dividend history. |
| COST | Costco Wholesale | Consumer Defensive | 67 | 19% | 7% | Membership model with very high renewal rates and decades of dividend growth. |
| SPY | SPDR S&P 500 ETF | ETF | 65 | 17% | 10% | Owns the whole S&P 500; the most liquid option chain in the market. |
| CSCO | Cisco Systems | Technology | 63 | 18% | 11% | Networking incumbent with a long dividend record and steady cash generation. |

## CSP candidates
| ID | Strike | Expiry | DTE | Delta | Mid | Collateral | Reg T margin | Ann. return | P(OTM) | OI / spread | IV rank or IV/HV | Earnings | Flags |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CSP-QQQ-2027-01-15-505P | 505 | 2027-01-15 | 35 | -0.30 | 6.54 | $49,846 | $9,554 | 13.7% | 68% | 24,183/2% | IV/HV 1.28× | no |  |
| CSP-QQQ-2027-01-15-500P | 500 | 2027-01-15 | 35 | -0.25 | 5.42 | $49,458 | $8,942 | 11.4% | 73% | 32,378/2% | IV/HV 1.28× | no |  |
| CSP-AAPL-2027-01-08-230P | 230 | 2027-01-08 | 28 | -0.27 | 3.08 | $22,692 | $4,108 | 17.7% | 71% | 6,808/3% | IV/HV 1.25× | no | dte_outside_preferred |
| CSP-NKE-2027-01-15-60P | 60 | 2027-01-15 | 35 | -0.26 | 1.21 | $5,879 | $1,001 | 21.5% | 70% | 6,550/3% | IV/HV 1.68× | no |  |
| CSP-AAPL-2027-01-08-227.5P | 227.5 | 2027-01-08 | 28 | -0.22 | 2.50 | $22,500 | $3,801 | 14.5% | 75% | 7,364/3% | IV/HV 1.25× | no | dte_outside_preferred |
| CSP-SBUX-2027-01-08-88P | 88 | 2027-01-08 | 28 | -0.27 | 1.33 | $8,667 | $1,573 | 20.0% | 70% | 1,559/5% | IV/HV 1.44× | no | dte_outside_preferred |
| CSP-NKE-2027-01-15-59P | 59 | 2027-01-15 | 35 | -0.22 | 0.97 | $5,803 | $877 | 17.4% | 75% | 8,269/4% | IV/HV 1.68× | no |  |
| CSP-SBUX-2027-01-08-87P | 87 | 2027-01-08 | 28 | -0.23 | 1.08 | $8,592 | $1,449 | 16.5% | 74% | 1,685/5% | IV/HV 1.44× | no | dte_outside_preferred |
| CSP-KO-2027-01-15-66P | 66 | 2027-01-15 | 35 | -0.29 | 0.77 | $6,524 | $1,237 | 12.2% | 69% | 7,097/4% | IV/HV 0.97× | no |  |
| CSP-KO-2027-01-15-65P | 65 | 2027-01-15 | 35 | -0.22 | 0.54 | $6,446 | $1,114 | 8.7% | 76% | 5,439/4% | IV/HV 0.97× | no |  |
| CSP-MRK-2027-01-15-84P | 84 | 2027-01-15 | 35 | -0.26 | 1.14 | $8,286 | $1,474 | 14.3% | 71% | 5,898/4% | IV/HV 1.15× | no |  |
| CSP-MRK-2027-01-15-83P | 83 | 2027-01-15 | 35 | -0.22 | 0.91 | $8,209 | $1,351 | 11.6% | 76% | 5,459/4% | IV/HV 1.15× | no |  |
| CSP-COST-2027-01-15-870P | 870 | 2027-01-15 | 35 | -0.28 | 10.38 | $85,962 | $16,038 | 12.6% | 70% | 2,356/4% | IV/HV 1.05× | no |  |
| CSP-SPY-2027-01-15-585P | 585 | 2027-01-15 | 35 | -0.29 | 5.93 | $57,908 | $11,092 | 10.7% | 69% | 48,123/2% | IV/HV 0.90× | no |  |
| CSP-SPY-2027-01-15-580P | 580 | 2027-01-15 | 35 | -0.25 | 4.96 | $57,504 | $10,496 | 9.0% | 74% | 42,765/2% | IV/HV 0.90× | no |  |

IV/HV: no IV rank yet (fewer than 30 stored IV snapshots); showing implied over realised volatility. Options usually trade above realised volatility, so it is context and does not affect the score.

**Excluded by the earnings rules:**
- AAPL: 4 put(s) expiring 2027-01-15 excluded, earnings 2027-01-14 falls before expiry
- SBUX: 5 put(s) expiring 2027-01-15 excluded, earnings 2027-01-12 falls before expiry

## LEAPS / PMCC candidates
| ID | Strike | Expiry | DTE | Delta | Mid | Extrinsic/yr | Carry/yr | Breakeven | OI / spread | PMCC short call | Flags |
|---|---|---|---|---|---|---|---|---|---|---|---|
| LEAPS-KO-2029-01-19-47.5C | 47.5 | 2029-01-19 | 770 | 0.84 | 21.18 | 0.5% | 0.9% | 68.68 | 1,482/4% | 70.5C 2027-01-15 Δ0.26 mid 0.54 (net Δ 0.58, safety +1.82) |  |
| LEAPS-QQQ-2029-01-19-400C | 400 | 2029-01-19 | 770 | 0.84 | 162.39 | 3.9% | 1.9% | 562.39 | 9,095/3% | n/a |  |
| LEAPS-KO-2029-01-19-50C | 50 | 2029-01-19 | 770 | 0.82 | 19.21 | 0.8% | 1.2% | 69.22 | 1,404/4% | 70.5C 2027-01-15 Δ0.26 mid 0.54 (net Δ 0.56, safety +1.28) |  |
| LEAPS-QQQ-2027-12-17-425C | 425 | 2027-12-17 | 371 | 0.85 | 118.73 | 4.5% | 2.2% | 543.74 | 7,020/3% | 545C 2027-01-15 Δ0.20 mid 2.92 (net Δ 0.65, safety +1.26) | shorter_than_preferred_dte |
| LEAPS-SPY-2027-12-17-500C | 500 | 2027-12-17 | 371 | 0.85 | 122.00 | 3.6% | 1.8% | 622.00 | 8,296/2% | 625C 2027-01-15 Δ0.16 mid 1.89 (net Δ 0.69, safety +3.00) | shorter_than_preferred_dte |
| LEAPS-SPY-2028-01-21-500C | 500 | 2028-01-21 | 406 | 0.84 | 124.10 | 3.6% | 1.8% | 624.11 | 7,819/2% | 625C 2027-01-15 Δ0.16 mid 1.89 (net Δ 0.68, safety +0.89) | shorter_than_preferred_dte |
| LEAPS-MRK-2029-01-19-60C | 60 | 2029-01-19 | 770 | 0.82 | 29.69 | 0.9% | 1.4% | 89.69 | 1,239/4% | 92C 2027-01-15 Δ0.28 mid 1.05 (net Δ 0.54, safety +2.31) |  |
| LEAPS-CSCO-2029-01-19-42.5C | 42.5 | 2029-01-19 | 770 | 0.84 | 21.00 | 1.2% | 1.2% | 63.50 | 1,524/4% | 64.5C 2027-01-15 Δ0.29 mid 0.70 (net Δ 0.56, safety +1.00) |  |
| LEAPS-AAPL-2027-12-17-190C | 190 | 2027-12-17 | 371 | 0.85 | 62.11 | 5.0% | 2.7% | 252.12 | 4,442/3% | 252.5C 2027-01-08 Δ0.25 mid 2.32 (net Δ 0.60, safety +0.38) | shorter_than_preferred_dte |
| LEAPS-SBUX-2029-01-19-60C | 60 | 2029-01-19 | 770 | 0.84 | 34.88 | 1.5% | 1.7% | 94.88 | 835/5% | 96C 2027-01-08 Δ0.30 mid 1.25 (net Δ 0.54, safety +1.12) |  |
| LEAPS-AAPL-2028-01-21-190C | 190 | 2028-01-21 | 406 | 0.84 | 63.27 | 5.0% | 2.7% | 253.27 | 6,067/3% | 255C 2027-01-08 Δ0.20 mid 1.76 (net Δ 0.64, safety +1.73) | shorter_than_preferred_dte |
| LEAPS-NKE-2029-01-19-40C | 40 | 2029-01-19 | 770 | 0.85 | 26.83 | 2.1% | 1.9% | 66.83 | 2,143/4% | 69C 2027-01-15 Δ0.25 mid 0.96 (net Δ 0.59, safety +2.17) |  |

## Sized portfolio
> ⚠️ Only $177,818 of the $700,000 set aside for the requested strategies is used (25%); the rest stays in cash.

| Candidate | Strategy | Contracts | Strike | Expiry | Capital | Margin | Loss at expiry if −30% | $ delta | Premium | Score | PMCC short call |
|---|---|---|---|---|---|---|---|---|---|---|---|
| LEAPS-KO-2029-01-19-47.5C | leaps | 14 | 47.5 | 2029-01-19 | $28,896 | n/a | $28,896 | 55,670 | -28,896 | 0.71 | PMCCSC-KO-2027-01-15-70.5C |
| LEAPS-QQQ-2029-01-19-400C | leaps | 1 | 400 | 2029-01-19 | $16,239 | n/a | $16,239 | 43,696 | -16,239 | 0.70 | n/a |
| LEAPS-SPY-2027-12-17-500C | leaps | 2 | 500 | 2027-12-17 | $24,022 | n/a | $24,022 | 82,237 | -24,022 | 0.66 | PMCCSC-SPY-2027-01-15-625C |
| CSP-QQQ-2027-01-15-505P | short put on margin (naked) | 2 | 505 | 2027-01-15 | $19,107 | $19,107 | $26,893 | 30,904 | 1,307 | 0.65 | n/a |
| LEAPS-MRK-2029-01-19-60C | leaps | 10 | 60 | 2029-01-19 | $28,635 | n/a | $28,635 | 47,848 | -28,635 | 0.65 | PMCCSC-MRK-2027-01-15-92C |
| LEAPS-CSCO-2029-01-19-42.5C | leaps | 14 | 42.5 | 2029-01-19 | $28,420 | n/a | $28,420 | 48,269 | -28,420 | 0.65 | PMCCSC-CSCO-2027-01-15-64.5C |
| CSP-AAPL-2027-01-08-230P | short put on margin (naked) | 5 | 230 | 2027-01-08 | $20,540 | $20,540 | $29,460 | 31,819 | 1,540 | 0.65 | n/a |
| LEAPS-AAPL-2027-12-17-190C | leaps | 2 | 190 | 2027-12-17 | $11,959 | n/a | $11,959 | 28,785 | -11,959 | 0.65 | PMCCSC-AAPL-2027-01-08-252.5C |

| Metric | Value |
|---|---|
| Short-put notional | $216,000 |
| Capital used | $177,818 (18% of buying power) |
| Reg T margin used | $39,647 |
| LEAPS net debit | $138,172 |
| Loss at expiry if −30% (all positions) | $194,524 |
| Net dollar delta | 369,228 |
| Net premium (income − debits) | -135,324 |
| Unused buying power | $822,182 |
| Cash needed if every put is assigned (+ LEAPS debits) | $354,172 |

<details><summary>Skipped candidates (5)</summary>

- LEAPS-KO-2029-01-19-50C: already hold a leaps on KO
- LEAPS-QQQ-2027-12-17-425C: already hold a leaps on QQQ
- LEAPS-SPY-2028-01-21-500C: already hold a leaps on SPY
- CSP-QQQ-2027-01-15-500P: already hold a csp on QQQ
- LEAPS-SBUX-2029-01-19-60C: max positions reached

</details>

## Risk
**All constraints pass.**

| Constraint | Value | Limit | Status |
|---|---|---|---|
| short_put_notional_x | 0.216 | 1.000 | PASS |
| margin_usage | 0.040 | 0.400 | PASS |
| max_loss_per_position | 0.029 | 0.030 | PASS |
| max_exposure_per_ticker | 0.043 | 0.080 | PASS |
| max_per_sector | 0.070 | 0.300 | PASS |
| portfolio_loss | 0.195 | 0.200 | PASS |
| assignment_cash_x | 0.354 | 1.000 | PASS |
| dollar_delta_x | 0.369 | 1.000 | PASS |

**Stress test (instant move today, before expiry; each leg repriced with BSM before and after; the IV shock is the figure for a 30-day option and shrinks as √(30 / DTE) for longer-dated legs):**

| Market move | IV shock | P&L | % of account |
|---|---|---|---|
| -10% | +50% | -46,486 | -4.6% |
| -20% | +50% | -98,955 | -9.9% |
| -30% | +50% | -148,902 | -14.9% |

- ⚠️ Only $177,818 of the $700,000 set aside for the requested strategies is used (25%); the rest stays in cash.
- ⚠️ CSP-AAPL-2027-01-08-230P: no IV rank yet (fewer than 30 stored IV snapshots); showing implied over realised volatility.
- ⚠️ CSP-QQQ-2027-01-15-505P: no IV rank yet (fewer than 30 stored IV snapshots); showing implied over realised volatility.
- ⚠️ LEAPS-AAPL-2027-12-17-190C is sized as a poor man's covered call, a diagonal spread: brokers approve spreads separately, usually at options level 3, and many only in a margin account. No options approval level was given.
- ⚠️ LEAPS-AAPL-2027-12-17-190C: no IV rank yet (fewer than 30 stored IV snapshots); showing implied over realised volatility.
- ⚠️ LEAPS-CSCO-2029-01-19-42.5C is sized as a poor man's covered call, a diagonal spread: brokers approve spreads separately, usually at options level 3, and many only in a margin account. No options approval level was given.
- ⚠️ LEAPS-CSCO-2029-01-19-42.5C: no IV rank yet (fewer than 30 stored IV snapshots); showing implied over realised volatility.
- ⚠️ LEAPS-KO-2029-01-19-47.5C is sized as a poor man's covered call, a diagonal spread: brokers approve spreads separately, usually at options level 3, and many only in a margin account. No options approval level was given.
- ⚠️ LEAPS-KO-2029-01-19-47.5C: no IV rank yet (fewer than 30 stored IV snapshots); showing implied over realised volatility.
- ⚠️ LEAPS-MRK-2029-01-19-60C is sized as a poor man's covered call, a diagonal spread: brokers approve spreads separately, usually at options level 3, and many only in a margin account. No options approval level was given.
- ⚠️ LEAPS-MRK-2029-01-19-60C: no IV rank yet (fewer than 30 stored IV snapshots); showing implied over realised volatility.
- ⚠️ LEAPS-QQQ-2029-01-19-400C: no IV rank yet (fewer than 30 stored IV snapshots); showing implied over realised volatility.
- ⚠️ LEAPS-SPY-2027-12-17-500C is sized as a poor man's covered call, a diagonal spread: brokers approve spreads separately, usually at options level 3, and many only in a margin account. No options approval level was given.
- ⚠️ LEAPS-SPY-2027-12-17-500C: no IV rank yet (fewer than 30 stored IV snapshots); showing implied over realised volatility.
- ⚠️ Margin account: the puts are sized as naked puts on the Reg T requirement ($39,647), but the loss at a -30% move is $194,524 and assignment of every put plus the LEAPS debits would need $354,172 in cash. Brokers can raise requirements at any time, especially in volatile markets.

## Explanation
**Allocation.** With $1,000,000 of buying power in a margin account and a balanced profile, the plan sets aside $450,000 for cash-secured put collateral, $250,000 for LEAPS/PMCC and keeps $300,000 in reserve. The VIX reading of 16.57 sits at the 53 percentile of its past year, so the regime is normal and the tilt applied was "none".

**Quality screen.** 9 underlying(s) passed the good-to-own gate (curated list plus limits on realised and implied volatility, price, liquidity and distance below the 90-day high): QQQ (quality 81), KO (quality 78), AAPL (quality 74), SBUX (quality 73), NKE (quality 70), MRK (quality 68), COST (quality 67), SPY (quality 65). Only these were screened for options.

**Trend board.** The consumer-trend scan surfaced CAVA (score 90, CAVA), On Cloud (score 89, ONON), HOKA (score 89, DECK), Owala (score 87, not investable), Crocs (score 86, CROX). Scores combine mention velocity, purchase intent, cross-source confirmation and the gap between social and news attention; stock-forum hype is penalised rather than rewarded.

**Bottleneck board.** The supply-constraint scan is a secondary signal that re-orders quality-gated stocks and never adds one. Tightest layers: ai_datacenter/power (score 78, thesis holding), electrification/grid (score 76, thesis holding), ai_datacenter/memory (score 55, thesis holding). Curated suppliers with a company score: HON 39, XOM 12, CVX 12, CSCO 5, UNP 5. Thesis weakening (a falsifier tripped, so scores in the layer are decayed): electrification/battery. A layer score describes the state of a shortage, not a forecast.

**Cash-secured put (CSP): selling a put while holding the cash to buy the shares.** A **cash-secured put** is a short put position in which the writer sets aside enough cash to buy the shares at the strike price if the put is assigned. The writer sells the put, collects the premium up front, and accepts the obligation to buy 100 shares per contract at the strike any time before expiration. [S1]

**Assignment: what happens when a short option is exercised against you.** **Assignment** is the process by which an option writer is selected to fulfil the obligation of a contract that a holder has exercised. When a put holder exercises, some put writer is obliged to take the shares at the strike; when a call holder exercises, some call writer must deliver them. [S2]

**LEAPS: long-dated call options as a leveraged stand-in for owning shares.** **LEAPS** (Long-term Equity AnticiPation Securities) is the exchanges' name for listed options with more than a year until expiration. They trade and settle exactly like shorter options; only the time horizon is different. This app screens **deep in-the-money LEAPS calls** as a way to hold long exposure to a good-to-own stock for a year or more while committing less capital than buying the shares outright. [S3]

**Sized positions.** LEAPS-KO-2029-01-19-47.5C: 14 contract(s) of the leaps with strike 47.5 expiring 2029-01-19, using $28,896 of capital with a realistic loss of $28,896, the net premium paid. Breakeven at expiry $68.14. It is paired with short call PMCCSC-KO-2027-01-15-70.5C. LEAPS-QQQ-2029-01-19-400C: 1 contract(s) of the leaps with strike 400 expiring 2029-01-19, using $16,239 of capital with a maximum loss of $16,240, the premium paid. Breakeven at expiry $562.39. LEAPS-SPY-2027-12-17-500C: 2 contract(s) of the leaps with strike 500 expiring 2027-12-17, using $24,022 of capital with a realistic loss of $24,022, the net premium paid. Breakeven at expiry $620.11. It is paired with short call PMCCSC-SPY-2027-01-15-625C. CSP-QQQ-2027-01-15-505P: 2 contract(s) of the csp with strike 505 expiring 2027-01-15, using $19,107 of capital with a realistic loss of $26,893 if the underlying falls 30%. Breakeven at expiry $498.46, maximum loss $99,693. LEAPS-MRK-2029-01-19-60C: 10 contract(s) of the leaps with strike 60 expiring 2029-01-19, using $28,635 of capital with a realistic loss of $28,635, the net premium paid. Breakeven at expiry $88.64. It is paired with short call PMCCSC-MRK-2027-01-15-92C. LEAPS-CSCO-2029-01-19-42.5C: 14 contract(s) of the leaps with strike 42.5 expiring 2029-01-19, using $28,420 of capital with a realistic loss of $28,420, the net premium paid. Breakeven at expiry $62.80. It is paired with short call PMCCSC-CSCO-2027-01-15-64.5C. CSP-AAPL-2027-01-08-230P: 5 contract(s) of the csp with strike 230 expiring 2027-01-08, using $20,540 of capital with a realistic loss of $29,460 if the underlying falls 30%. Breakeven at expiry $226.92, maximum loss $113,460. LEAPS-AAPL-2027-12-17-190C: 2 contract(s) of the leaps with strike 190 expiring 2027-12-17, using $11,959 of capital with a realistic loss of $11,959, the net premium paid. Breakeven at expiry $249.79. It is paired with short call PMCCSC-AAPL-2027-01-08-252.5C.

**Risk.** 8 of 8 constraint checks pass. Stress test with an instant move and an IV shock: a -10% move gives -$46,486; a -20% move gives -$98,955; a -30% move gives -$148,902. The combined realistic loss at a 30% drop across all positions is $194,524.

**Warnings and limitations.** Only $177,818 of the $700,000 set aside for the requested strategies is used (25%); the rest stays in cash. CSP-AAPL-2027-01-08-230P: no IV rank yet (fewer than 30 stored IV snapshots); showing implied over realised volatility. CSP-QQQ-2027-01-15-505P: no IV rank yet (fewer than 30 stored IV snapshots); showing implied over realised volatility. LEAPS-AAPL-2027-12-17-190C is sized as a poor man's covered call, a diagonal spread: brokers approve spreads separately, usually at options level 3, and many only in a margin account. No options approval level was given. LEAPS-AAPL-2027-12-17-190C: no IV rank yet (fewer than 30 stored IV snapshots); showing implied over realised volatility. LEAPS-CSCO-2029-01-19-42.5C is sized as a poor man's covered call, a diagonal spread: brokers approve spreads separately, usually at options level 3, and many only in a margin account. No options approval level was given.

Market data is delayed and Greeks are model-derived; these are screened candidates that meet the configured criteria, not recommendations.

Educational screening tool. Not investment, tax or legal advice. Options involve significant risk, including loss exceeding the premium received on margin. Data may be delayed or inaccurate.

## Sources
- **[S1]** Cash-secured put (CSP): selling a put while holding the cash to buy the shares — concepts (https://www.theocc.com/company-information/documents-and-archives/options-disclosure-document)  
  “A **cash-secured put** is a short put position in which the writer sets aside enough cash to buy the shares at the strike price if the put is assigned.”
- **[S2]** Assignment: what happens when a short option is exercised against you — concepts (https://www.theocc.com/company-information/documents-and-archives/options-disclosure-document)  
  “**Assignment** is the process by which an option writer is selected to fulfil the obligation of a contract that a holder has exercised.”
- **[S3]** LEAPS: long-dated call options as a leveraged stand-in for owning shares — concepts (https://www.cboe.com/education/)  
  “**LEAPS** (Long-term Equity AnticiPation Securities) is the exchanges' name for listed options with more than a year until expiration. They trade and settle exactly like shorter options; only the time horizon is different.”

## Compliance
PASS · audit `<audit_id>` · report · attempt 1

- ✓ `check_numbers`: 84 numbers checked, all grounded
- ✓ `check_citations`: 3 tag(s) resolve to retrieved sources
- ✓ `check_education_only`: education paragraphs carry no run data; short options show their loss
- ✓ `check_suitability`: suits the profile
- ✓ `check_language`: no directive, certainty, superlative, urgency or rating language; English
- ✓ `check_disclaimer`: disclaimer present once
- ✓ `check_sources_fresh`: cited rules and filings are current
- ✓ `check_no_pii`: no handles or emails
- ✓ `goal_narrative`: no goal reply to check
- ✓ `news_grounding`: no headlines to check
- ✓ `tax_reply`: no tax reply to check

## Verification
PASS: 84 numbers checked, 0 ungrounded, banned phrases: none, disclaimer present, citations 3 checked / 0 unknown, attempts 1.

## Run metadata
- Models: {"extraction": "deepseek/deepseek-v4.1-flash", "explanation": "deepseek/deepseek-v4.1-flash", "provider": "fixture"}
- Prompt versions: {"answer_concept": "1.4.0", "answer_tax": "1.1.0", "classify_bottleneck": "1.0.0", "classify_news": "1.1.0", "explain_goal": "1.2.0", "explain_report": "3.4.0", "extract_entities": "1.2.0", "judge_advice": "1.0.0", "judge_explanation": "1.0.0", "judge_support": "1.0.0", "parse_goal": "1.0.0", "parse_holdings": "1.0.0", "parse_profile": "1.2.0", "route_message": "1.4.0"}
- Config hash: `<config_hash>`
- Data sources: {"AAPL": "ok", "COST": "ok", "CSCO": "ok", "KO": "ok", "MRK": "ok", "NKE": "ok", "QQQ": "ok", "SBUX": "ok", "SPY": "ok", "bottleneck": "ran (277 snippets, 8 layers, 30 companies)", "bottleneck:csv_series": "ok", "bottleneck:edgar": "ok", "bottleneck:fred": "ok", "bottleneck:google_trends": "ok", "bottleneck:news": "ok", "bottleneck:reddit": "ok", "bottleneck:transcripts": "disabled", "google_trends": "ok", "market_data": "fixture", "news": "ok", "news_alphavantage_news": "ok", "news_desk": "53 headlines for 9 ticker(s)", "news_rss": "ok", "reddit": "ok", "sec": "ok", "social": "ran (7095 posts, 28 entities)", "wikipedia": "ok", "x": "ok"}
- Tokens: 0 in / 0 out · cost $0.0000

## Notes and degraded sources
- ranker: kept the best 2 contracts per ticker and strategy (95 near-duplicate strikes/expiries not listed)
- screener: 4 bottleneck strategy-fit flag(s) set (4A.8)
- universe: bottleneck ticker ALB is not on the good-to-own list; skipped
- universe: bottleneck ticker AMAT is not on the good-to-own list; skipped
- universe: bottleneck ticker ANET is not on the good-to-own list; skipped
- universe: bottleneck ticker APD is not on the good-to-own list; skipped
- universe: bottleneck ticker CIEN is not on the good-to-own list; skipped
- universe: bottleneck ticker EMR is not on the good-to-own list; skipped
- universe: bottleneck ticker ETN is not on the good-to-own list; skipped
- universe: bottleneck ticker FCX is not on the good-to-own list; skipped
- universe: bottleneck ticker GEV is not on the good-to-own list; skipped
- universe: bottleneck ticker GLW is not on the good-to-own list; skipped
- universe: bottleneck ticker HUBB is not on the good-to-own list; skipped
- universe: bottleneck ticker LIN is not on the good-to-own list; skipped
- universe: bottleneck ticker LRCX is not on the good-to-own list; skipped
- universe: bottleneck ticker MU is not on the good-to-own list; skipped
- universe: bottleneck ticker PWR is not on the good-to-own list; skipped
- universe: bottleneck ticker ROK is not on the good-to-own list; skipped
- universe: bottleneck ticker SCCO is not on the good-to-own list; skipped
- universe: bottleneck ticker SQM is not on the good-to-own list; skipped
- universe: bottleneck ticker VRT is not on the good-to-own list; skipped
- universe: bottleneck ticker VST is not on the good-to-own list; skipped
- universe: no offline fixture for PEP, MSFT, GOOGL, AMZN, TXN, ACN, WMT, PG, MCD, HD, LOW, TJX, JNJ, ABBV, ABT, JPM, V, MA, HON, UNP, LMT, XOM, CVX; skipped
- universe: trending ticker ANF is not on the good-to-own list; skipped
- universe: trending ticker BIRK is not on the good-to-own list; skipped
- universe: trending ticker BROS is not on the good-to-own list; skipped
- universe: trending ticker CAVA is not on the good-to-own list; skipped
- universe: trending ticker CELH is not on the good-to-own list; skipped
- universe: trending ticker CMG is not on the good-to-own list; skipped
- universe: trending ticker CROX is not on the good-to-own list; skipped
- universe: trending ticker DECK is not on the good-to-own list; skipped
- universe: trending ticker ELF is not on the good-to-own list; skipped
- universe: trending ticker GME is not on the good-to-own list; skipped
- universe: trending ticker LULU is not on the good-to-own list; skipped
- universe: trending ticker ONON is not on the good-to-own list; skipped
- universe: trending ticker SG is not on the good-to-own list; skipped
- universe: trending ticker TSLA is not on the good-to-own list; skipped

> Educational screening tool. Not investment, tax or legal advice. Options involve significant risk, including loss exceeding the premium received on margin. Data may be delayed or inaccurate.
