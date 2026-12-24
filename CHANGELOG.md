# Changelog

## [Unreleased]

## [0.3.0] - 2026-12-24
### Added
- Future models: equipment whose rating changes, in the report, `*-rating-changes.csv`, JSON and Markdown.
- Several areas at once: a side-by-side comparison in the report, `areas-side-by-side.csv`, JSON and Markdown.
- Fault results that don't match their source impedance (FL-001) say which substations they cluster at.
- SW-002 points out when one making rating is used across several breaking ratings, which suggests a default value.
- Line ratings by season, with length, impedance and where each end connects.

### Changed
- Examples of high switchgear duty show the worst breaker at each substation, not several from one.

### Fixed
- False alarms found on NGED's South Wales and South West models: equivalent branches that join voltages (TOPO-003),
  sections supplied across a boundary with another network (TOPO-001) and voltage regulators (TX-004).
- Equipment that comes back under a new id was reported as both removed and added. It is now matched by name.

## [0.2.0] - 2026-12-24
### Added
- New HTML report: headline figures, charts of switchgear duty, demand headroom and fault levels, a
  measure of how much of the data can be used, filterable tables, dark mode and print styles.
- Transformer ratings from operational limits, including NGED's seasonal series, and percentage impedance on that rating (TX-003 to TX-005).
- Fault-level table in kA and MVA, with checks for implausible values (FL-003) and for closed switches
  whose two sides disagree (FL-004).
- Demand headroom in the next forecast year (CAP-002).
- Comparison of future models with the existing network: equipment added and removed, fault levels that move.
- Checks for broken references (REF-001), mixed voltages at a node (TOPO-003) and lines with no thermal
  rating (LINE-005).
- Support for class names in Ofgem's 2024 profile that differ from NGED's files, and for annual demand figures.
- `ltds-check --demo`: a report on an invented network, with no data to download.
- A browser version (`web/`) that keeps files on your computer.
- `run_models()`, which returns `Result` objects; transformer and fault-level CSV files; a Markdown summary.

### Changed
- No dependencies: `lxml` is no longer needed.
- Breakers held in a line are matched to their substation by following connections through switches.
- CSV files start with a byte-order mark, so Excel reads names correctly.
- Files that declare XML entities are refused rather than read with the entities left out.

### Fixed
- Sorting any table after the first in the HTML report sorted by the wrong column, or not at all.
- Unreadable files gave a Python traceback instead of saying which file and why.
- `ltds-check *.zip` now works in the Windows command prompt.
- Names starting with `=`, `+`, `-` or `@` can no longer run as formulas when a CSV is opened in Excel.
- The weekly real-data job failed when NGED's portal refused the download (HTTP 403). It now accepts an API
  token and reports a refusal as a warning.
- The pandapower check used the plain CGMES 3.0 import instead of pandapower's LTDS mode.

## [0.1.0] - 2026-12-06
### Added
- Loader for GB LTDS CIM publications: zips (nested), folders or XML files, grouped into one model per
  licence area, model kind and scenario date, with protection against oversized or deeply nested archives.
- Checks: unsupplied network sections, dangling branches, line and transformer impedance plausibility,
  placeholder and inconsistent switchgear ratings, published fault results against IEC 60909, switchgear
  breaking and making duty, demand headroom.
- HTML, JSON and CSV reports and a command-line tool (`ltds-check`).
- Weekly job that runs on NGED's published models and tries pandapower's CIM import.
