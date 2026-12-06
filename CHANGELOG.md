# Changelog

## [Unreleased]

## [0.1.0] - 2026-12-06
### Added
- Loader for GB LTDS CIM publications: zips (nested), folders or XML files, grouped into one model per
  licence area, model kind and scenario date, with protection against oversized or deeply nested archives.
- Checks: unsupplied network sections, dangling branches, line and transformer impedance plausibility,
  placeholder and inconsistent switchgear ratings, published fault results against IEC 60909, switchgear
  breaking and making duty, demand headroom.
- HTML, JSON and CSV reports and a command-line tool (`ltds-check`).
- Weekly job that runs on NGED's published models and tries pandapower's CIM import.
