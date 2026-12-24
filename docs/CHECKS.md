# What ltds-check checks

Every check reads only what the network operator published. A finding means "worth a look or worth
asking about", not "wrong". Thresholds are deliberately wide so that a finding is rarely noise.

| Code | Severity | What it looks for | Why it matters |
| --- | --- | --- | --- |
| REF-001 | error | References to equipment, nodes, containers or voltages that aren't in the model | Parts of the network can't be connected up; often a profile that wasn't downloaded |
| TOPO-000 | info | How many separate network sections there are with normally open switches open | GB distribution networks run as separate groups behind each grid supply point; this is a sanity check on the count |
| TOPO-001 | error | Sections with no equivalent injection (no grid infeed) | Nothing supplies them in the normal running arrangement: a missing infeed, or a switch wrongly marked open. Sections that reach a boundary point are left out, as the network next door supplies them |
| TOPO-002 | warning | Branches or switches connected at one end only | They should join two nodes |
| TOPO-003 | error | Nodes where lines, switches or busbars of different nominal voltages meet | Only a transformer can join two voltages, so studies would use the wrong base. Equivalent branches are left out: they stand in for a network that isn't modelled |
| LINE-001 | warning | Line sections with no length or zero length | Per-km checks can't be made |
| LINE-002 | error | Missing r or x, x ≤ 0, or r < 0 | Non-physical impedance breaks any study |
| LINE-003 | warning | Positive-sequence reactance outside 0.02–0.6 Ω/km | 11–132 kV cables are roughly 0.07–0.15 Ω/km and overhead lines 0.3–0.45 Ω/km. Values far outside usually mean a length in metres, or a whole-circuit impedance |
| LINE-004 | warning | No r0/x0 when a short-circuit profile is present | Earth-fault levels can't be calculated |
| LINE-005 | warning | Line sections with no current or apparent power limit | Loading can't be checked |
| TX-001 | warning | More than 90% of transformer windings share one ratedS | Usually the study's calculation base (often 100 MVA), not nameplate ratings. Percentage impedance worked out from it is wrong |
| TX-002 | error | Windings without rated voltage or reactance | Transformer impedance unknown |
| TX-003 | info | Transformers whose ratedS is outside the range of their operational limits (5% margin) | The limits are normally the usable rating, so the report uses those |
| TX-004 | warning | Impedance outside 3–60% on the transformer's own rating | GB grid and primary transformers are mostly 10–30%. Usually an impedance on the wrong base. Voltage regulators (the same voltage on both sides) are left out |
| TX-005 | error | Winding rated voltage more than 20% from its node's nominal voltage | Swapped windings or a wrong connection |
| SW-001 | warning | Switch continuous ratings of 1 A or less | Placeholder values; don't use them for thermal studies |
| SW-002 | warning | Breaker making rating outside 2.4–2.8 × breaking rating | IEC 62271-100 sets making current at 2.5 × breaking (50 Hz), 2.6–2.7 for 60 Hz or high X/R. Making duty for these breakers is marked as based on a suspect rating and left out of DUTY-M |
| SW-003 | warning | Breakers with no short-circuit rating | Duty can't be assessed |
| FL-000 | info | Published peak currents compared with the IEC 60909 estimate from the published source impedance | Shows whether the published results hang together |
| FL-001 | warning | Published breaking current above the IEC 60909 initial current, or peak more than 10–20% from the IEC estimate | Results inconsistent with their own source impedance |
| FL-002 | warning | Busbars with no published fault level | Gaps in the results |
| FL-003 | warning | Three-phase fault level above 40 kA (up to 72.5 kV), 50 kA (up to 145 kV) or 63 kA (higher) | Above what switchgear is commonly made for, so more likely a modelling slip |
| FL-004 | info | Fault levels more than 5% apart on the two sides of a closed switch | A closed switch has almost no impedance, so the results may be from another running arrangement |
| DUTY-B / DUTY-M | warning | Breakers whose published breaking or making duty is at least 95% of the recorded rating | See below |
| CAP-001 | warning | Demand groups whose published maximum load exceeds firm capacity | Firm capacity is what's left after the worst single outage |
| CAP-002 | warning | Demand groups within firm capacity now but above it in the next future model | Headroom that is about to disappear. Uses today's firm capacity if the future model doesn't publish one |

## Switchgear duty

For every breaker, ltds-check takes the published fault level (three-phase and single-phase) at each
of its terminals and divides it by the breaker's published rating:

- **Breaking duty** = symmetrical breaking current ÷ rated short-circuit breaking current
- **Making duty** = peak current ÷ rated short-circuit making current

The worst value per breaker is reported, and the HTML report groups breakers by substation. Operators
often place breakers in a line rather than a substation; for those, ltds-check follows the
connections through up to 8 switches to find the substation.

95% is used because NGED's publication notes say that switchgear duty exceeding 95% of the currently
recorded asset rating "indicates that further assessment is required", and does not in itself confirm
that switchgear is overstressed. Recorded ratings can be conservative, can include limits from
disconnectors or other equipment, and may be under review. Treat a high figure as a question to ask
the network operator.

## Transformer ratings and impedance

`ratedS` is often the study's calculation base, so the rating is taken from the operational limits on
the highest-voltage winding instead, leaving out reverse-power-flow limits. Limits can be single values
or a series with one value per season; where there are several, the lowest is used. Current limits are converted with √3 · U · I.

Percentage impedance = 100 · S · Σ(Z / U²), adding both windings, each with its own rated voltage. It
is worked out for two-winding transformers only.

## Line ratings

The current rating for each season, from the line's operational limits. Seasons are recognised by the names
the operator gives them (spring, summer, autumn, winter); a single value is used for all four. Limits
published in MVA are converted to amps at nominal voltage. Where a line has limits at both ends, the lower is used. Each end is named by its substation, or by its node
where it meets another line at a tee or pole.

## Demand headroom

Headroom = firm capacity − maximum load, for each season (or for the year, where one value is published).
Ofgem's LTDS data exchange specification gives both in MVA, so they are compared directly. The power
factor published beside the load is for working out MW and MVAr; it isn't applied here.

## How much of the data can be used

The report counts, for each kind of value, how many items have one that is present and believable: for
example breakers whose continuous rating isn't the 1 A placeholder. It says nothing about whether the
believable values are right. Kinds that a file leaves out altogether are not listed: NGED's future-year
models, for example, have no switchgear ratings, fault levels or firm capacity by design.

## Comparing with a future model

Objects are matched by their id. Some come back under a new id, because equipment is replaced or part of
the network is modelled again; those are matched by name, as long as only one unmatched item on each side
has it. The report says how many were.

Ratings are compared for transformers and lines (lowest seasonal limit) and breakers (three-phase breaking
rating), where both models publish them. A future file that isn't a full network model (fewer than half the
nodes of the existing one) is used for the demand forecast but not compared.

## Areas side by side

When existing models for two or more areas are checked together, the report compares them. Shares are of the
items that could be assessed: breakers with a published fault level and rating, demand groups with a load and a
firm capacity, nodes with a fault result. Areas can differ because of how they are modelled or recorded, so a
higher share is not a ranking of the networks.

## Fault-result consistency (FL-000, FL-001)

From the published source resistance R and reactance X at a node:

- initial symmetrical current I″k = c · Un / (√3 · |R + jX|), with c = 1.1 (IEC 60909 maximum)
- peak factor κ = 1.02 + 0.98 · e^(−3R/X), and peak current ip ≈ κ · √2 · I″k

The published breaking current should not exceed I″k, and the published peak should be close to the
estimate. Small differences are expected because the operator's software uses the full IEC 60909 method.
