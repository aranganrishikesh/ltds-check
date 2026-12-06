# ltds-check

**Engineering checks for GB distribution network models published under the Long Term Development
Statement (LTDS).** Point it at a network operator's LTDS CIM download and get a report of
switchgear fault duty by substation, demand headroom, and data problems that would trip up anyone
using the model.

```text
$ ltds-check ltds-cim-west-midlands.zip
WMIDS · existing · 2026-10-15  (equipment, shortCircuit, shortCircuitResult, systemCapacity)
  4,528 nodes, 746 line sections, 536 transformers, 2,139 breakers
  [Check] CAP-001  Demand groups loaded above firm capacity (2)
  [Check] DUTY-B   Switchgear breaking duty at or above 95% of the recorded rating (59)
  [Check] SW-001   Breaker continuous ratings that look like placeholders (2,055)
  [Check] SW-002   Breaker making rating doesn't match its breaking rating (270)
  [Check] TX-001   Almost every transformer has the same rated power (1,135)
  ...
Wrote ltds-check-report/ltds-check.html, ltds-check.json and CSV tables
```

## Why

Since November 2025 GB distribution network operators publish their network models in the Common
Information Model (CIM), a machine-readable format based on CGMES. The data is new, large and
uneven: ratings stored as placeholders, transformer ratings that are really the study base,
making ratings that don't match breaking ratings. Generic CIM viewers and validators check that a
file follows the standard. ltds-check asks engineering questions instead:

- **Where is switchgear fault duty close to or above its recorded rating?** Using the operator's own
  published fault levels and breaker ratings, per breaker and per substation.
- **Which demand groups have their maximum load above firm capacity?**
- **Which values in the model shouldn't be trusted for a study?**

It is meant for connection developers and consultants screening sites, students and researchers
learning from real networks, and network operators checking their own publications.

## Install and run

```sh
pip install git+https://github.com/aranganrishikesh/ltds-check
ltds-check path/to/ltds-cim-area.zip            # a zip (nested zips are fine), a folder or .xml files
ltds-check *.zip -o report --existing-only      # several areas, skip future-year models
```

Requires Python 3.10+ and lxml. Output goes to `ltds-check-report/`:

- `ltds-check.html`: one page per model with findings, switchgear duty by substation and demand headroom
- `ltds-check.json`: everything, for your own analysis
- `*-switchgear-duty.csv`, `*-demand-headroom.csv`: one row per breaker and per demand group

Use it from Python too:

```python
import ltdscheck as lc
for model in lc.load("ltds-cim-west-midlands.zip"):
    summary, findings, duty, headroom = lc.run_all(model)
    worst = [r for r in duty if r.utilisation >= 1 and not r.rating_suspect]
```

`--fail-on error` makes the command exit with status 1 when there are errors, so network operators
can use it in their own publishing pipeline.

## What it checks

Topology (unsupplied sections, dangling branches), line and transformer impedance plausibility,
placeholder and inconsistent switchgear ratings, the consistency of published fault results with
their own source impedance (IEC 60909), switchgear breaking and making duty, and demand headroom.
Every check, threshold and reason is in [docs/CHECKS.md](docs/CHECKS.md).

**Read high switchgear duty as a question, not a conclusion.** The report compares the operator's
published fault levels with its published ratings. Recorded ratings can be conservative, include
limits from other equipment, or be under review.

## Where to get the data

Each network operator publishes LTDS CIM files on its open data portal. Some need a free account
or a data request first.

| Operator | Licence areas | Where |
| --- | --- | --- |
| National Grid Electricity Distribution | East Midlands, West Midlands, South Wales, South West | [LTDS Common Information Model](https://connecteddata.nationalgrid.co.uk/dataset/ltds-common-information-model) |
| UK Power Networks | Eastern, London, South Eastern | [UKPN open data portal](https://ukpowernetworks.opendatasoft.com/explore/dataset/ukpn-ltds-cim) (shared data: request form) |
| Northern Powergrid | North East, Yorkshire | [NPg open data portal](https://northernpowergrid.opendatasoft.com/explore/dataset/ltds-cim-files) |
| SSEN Distribution | North of Scotland, Southern England | [SSEN data portal](https://data.ssen.co.uk/) |
| SP Energy Networks | Central and Southern Scotland, Merseyside and North Wales | SPEN's LTDS page |
| Electricity North West | North West England | ENWL's LTDS page |

ltds-check has been tested on NGED's West Midlands model (November 2026). Reports from other areas
are very welcome: open an issue with what worked and what didn't.

## Related projects

- [pandapower](https://www.pandapower.org/) can import CGMES and LTDS CIM for power-flow and
  short-circuit studies.
- [CIMLens](https://github.com/m-mirz/cimlens-site) explores and validates CGMES data in the browser.
- [OpenCGMES](https://opencgmes.soptim.de/) validates CIM files against SHACL rules.

ltds-check doesn't replace these. It answers GB-specific engineering questions from the published data.

## Roadmap

- Test against every GB operator's publication and compare them side by side
- Existing vs future-year models: what changes, and where headroom disappears
- An independent IEC 60909 fault calculation to cross-check published results
- A browser version (no install, files never leave your computer)

## Contributing

New checks, fixes for false alarms and test models from other operators are all welcome. See
[CONTRIBUTING.md](CONTRIBUTING.md). Questions and ideas: [Discussions](https://github.com/aranganrishikesh/ltds-check/discussions).

## Licence

Code: [MIT](LICENSE). The tool doesn't include any network data; you download it from the operator
under that operator's licence.
