# What ltds-check checks

Every check reads only what the network operator published. A finding means "worth a look or worth
asking about", not "wrong". Thresholds are deliberately wide so that a finding is rarely noise.

| Code | Severity | What it looks for | Why it matters |
| --- | --- | --- | --- |
| TOPO-000 | info | How many separate network sections there are with normally open switches open | GB distribution networks run as separate groups behind each grid supply point; this is a sanity check on the count |
| TOPO-001 | error | Sections with no equivalent injection (no grid infeed) | Nothing supplies them in the normal running arrangement: a missing infeed, or a switch wrongly marked open |
| TOPO-002 | warning | Branches or switches connected at one end only | They should join two nodes |
| LINE-001 | warning | Line sections with no length or zero length | Per-km checks can't be made |
| LINE-002 | error | Missing r or x, x ≤ 0, or r < 0 | Non-physical impedance breaks any study |
| LINE-003 | warning | Positive-sequence reactance outside 0.02–0.6 Ω/km | 11–132 kV cables are roughly 0.07–0.15 Ω/km and overhead lines 0.3–0.45 Ω/km. Values far outside usually mean a length in metres, or a whole-circuit impedance |
| LINE-004 | warning | No r0/x0 when a short-circuit profile is present | Earth-fault levels can't be calculated |
| TX-001 | warning | More than 90% of transformer windings share one ratedS | Usually the study's calculation base (often 100 MVA), not nameplate ratings. Percentage impedance worked out from it is wrong |
| TX-002 | error | Windings without rated voltage or reactance | Transformer impedance unknown |
| SW-001 | warning | Switch continuous ratings of 1 A or less | Placeholder values; don't use them for thermal studies |
| SW-002 | warning | Breaker making rating outside 2.4–2.8 × breaking rating | IEC 62271-100 sets making current at 2.5 × breaking (50 Hz), 2.6–2.7 for 60 Hz or high X/R. Making duty for these breakers is marked as based on a suspect rating and left out of DUTY-M |
| SW-003 | warning | Breakers with no short-circuit rating | Duty can't be assessed |
| FL-000 | info | Published peak currents compared with the IEC 60909 estimate from the published source impedance | Shows whether the published results hang together |
| FL-001 | warning | Published breaking current above the IEC 60909 initial current, or peak more than 10–20% from the IEC estimate | Results inconsistent with their own source impedance |
| FL-002 | warning | Busbars with no published fault level | Gaps in the results |
| DUTY-B / DUTY-M | warning | Breakers whose published breaking or making duty is at least 95% of the recorded rating | See below |
| CAP-001 | warning | Demand groups whose published maximum load exceeds firm capacity | Firm capacity is what's left after the worst single outage |

## Switchgear duty

For every breaker, ltds-check takes the published fault level (three-phase and single-phase) at each
of its terminals and divides it by the breaker's published rating:

- **Breaking duty** = symmetrical breaking current ÷ rated short-circuit breaking current
- **Making duty** = peak current ÷ rated short-circuit making current

The worst value per breaker is reported, and the HTML report groups breakers by substation.

95% is used because NGED's publication notes say that switchgear duty exceeding 95% of the currently
recorded asset rating "indicates that further assessment is required", and does not in itself confirm
that switchgear is overstressed. Recorded ratings can be conservative, can include limits from
disconnectors or other equipment, and may be under review. Treat a high figure as a question to ask
the network operator.

## Fault-result consistency (FL-000, FL-001)

From the published source resistance R and reactance X at a node:

- initial symmetrical current I″k = c · Un / (√3 · |R + jX|), with c = 1.1 (IEC 60909 maximum)
- peak factor κ = 1.02 + 0.98 · e^(−3R/X), and peak current ip ≈ κ · √2 · I″k

The published breaking current should not exceed I″k, and the published peak should be close to the
estimate. Small differences are expected because the operator's software uses the full IEC 60909 method.
