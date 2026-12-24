# ltds-check

[![CI](https://github.com/aranganrishikesh/ltds-check/actions/workflows/ci.yml/badge.svg)](https://github.com/aranganrishikesh/ltds-check/actions/workflows/ci.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue)](LICENSE)

**Engineering checks for GB distribution network models published under the Long Term Development
Statement (LTDS).** Point it at a network operator's LTDS CIM download and get a report of
switchgear fault duty, demand headroom now and in the next forecast year, fault levels, real
transformer ratings, and which of the data you can trust in a study.

![Part of an ltds-check report, made from the invented demo network](docs/report.png)

See one for yourself, with no data to download (the network is invented):

```sh
pip install git+https://github.com/aranganrishikesh/ltds-check
ltds-check --demo
```

## Why

Since November 2025 GB distribution network operators publish their network models in the Common
Information Model (CIM), a machine-readable format based on CGMES. The data is new, large and
uneven: ratings stored as placeholders, transformer ratings that are really the study base,
making ratings that don't match breaking ratings. Generic CIM viewers and validators check that a
file follows the standard. ltds-check asks engineering questions instead:

- **Where is switchgear fault duty close to or above its recorded rating?** Using the operator's own
  published fault levels and breaker ratings, per breaker and per substation.
- **Which demand groups are above firm capacity, or forecast to be?**
- **What changes between today's network and the operator's future model?** Equipment added and
  removed, and busbars whose fault level moves.
- **Which values in the model shouldn't be trusted for a study?**

It is meant for connection developers and consultants screening sites, students and researchers
learning from real networks, and network operators checking their own publications.

## Install and run

```sh
pip install git+https://github.com/aranganrishikesh/ltds-check
ltds-check path/to/ltds-cim-area.zip            # a zip (nested zips are fine), a folder or .xml files
ltds-check *.zip -o report --existing-only      # several areas side by side, skip future-year models
```

Requires Python 3.10 or newer and nothing else. Output goes to `ltds-check-report/`:

- `ltds-check.html`: one self-contained page with charts, findings, and tables you can sort and filter
- `*.csv`: switchgear duty, demand headroom, transformers, line ratings, fault levels and rating
  changes, one file each per model
- `ltds-check.json`: everything, for your own analysis
- `ltds-check.md`: a short summary to paste into an issue or CI job (add `--format html,json,csv,md`)

Use it from Python too:

```python
import ltdscheck as lc

for result in lc.run_models(lc.load("ltds-cim-west-midlands.zip")):
    print(result.summary["model"], len(result.findings), "findings")
    worst = [r for r in result.duty if r.utilisation >= 1 and not r.rating_suspect]
```

`--fail-on error` makes the command exit with status 1 when there are errors, so network operators
can use it in their own publishing pipeline.

### In the browser

[`web/`](web) is a version that needs no install: drop in a zip and read the report. It runs the same
Python code inside the page with [Pyodide](https://pyodide.org), and the page's security policy stops
it sending anything to another site, so files stay on your computer. To run it yourself, see
[tools/build_web.py](tools/build_web.py).

## What it checks

Topology (unsupplied sections, dangling branches, mixed voltages, broken references), line and
transformer impedance, thermal ratings, placeholder and inconsistent switchgear ratings, the
consistency of published fault results with their own source impedance (IEC 60909), implausible fault
levels, switchgear breaking and making duty, and demand headroom now and forecast.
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

ltds-check has been run on NGED's West Midlands and East Midlands models (November 2026). It also reads the class names
in Ofgem's 2024 profile where they differ from NGED's files, but hasn't yet been run on other
operators' publications. Reports are very welcome: open an issue with what worked and what didn't.

## Related projects

- [pandapower](https://www.pandapower.org/) can import LTDS CIM (`cgmes_version="ltds"`) for power-flow and
  short-circuit studies.
- [CIMLens](https://github.com/m-mirz/cimlens-site) explores and validates CGMES data in the browser.
- [Busbar](https://github.com/piotch/busbar) researches GB grid open data and checks LTDS files against the
  official SHACL constraints.
- [OpenCGMES](https://opencgmes.soptim.de/) validates CIM files against SHACL rules.

ltds-check doesn't replace these. It answers GB-specific engineering questions from the published data.

## Roadmap

- Test against every GB operator's publication and compare them side by side
- An independent IEC 60909 fault calculation to cross-check published results

## Contributing

New checks, fixes for false alarms and test models from other operators are all welcome. See
[CONTRIBUTING.md](CONTRIBUTING.md). Questions and ideas: [open an issue](https://github.com/aranganrishikesh/ltds-check/issues).

## Licence

Code: [MIT](LICENSE). The tool doesn't include any network data; you download it from the operator
under that operator's licence.
