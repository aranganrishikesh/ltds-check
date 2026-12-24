# Contributing to ltds-check

Thanks for helping. The most useful contributions are:

1. **Running it on another operator's data** and reporting what happened (use the "Ran it on another
   operator's data" issue form).
2. **Fixing false alarms.** If a check flags a value that is legitimate, explain why; the threshold or
   the check should change.
3. **New checks** that answer an engineering question from the published data.

## Set up

```sh
git clone https://github.com/aranganrishikesh/ltds-check.git
cd ltds-check
pip install -e ".[test]"
pytest
```

## Adding a check

1. Add a function to `src/ltdscheck/checks.py` that returns `Finding`s, and call it from `check_model`.
2. Give it a code (`AREA-NNN`), a severity (error = data that breaks a study, warning = worth checking,
   info = context) and a plain-English detail that says why it matters.
3. Add a test: extend the small model in `tests/conftest.py`, or build one like those in `tests/test_v020.py`.
4. Document it in `docs/CHECKS.md` with the threshold and the reason for it.
5. Run it on a real publication and mention the counts in your pull request.

## Working on the report or the web version

`ltds-check --demo` makes a full report from an invented network. The page is built in
`src/ltdscheck/html_report.py` and must stay self-contained: no external scripts, fonts or images. The web
version is in `web/`; `tools/build_web.py` says how to build and open it.

## Rules

- **No network data in the repository.** Operators publish under their own licences; tests use the
  synthetic model. Small extracts for a test need the licence checked first.
- **Plain language in findings.** The reader may be a developer, not a CIM specialist.
- **Be careful with conclusions.** Findings describe the published data; they don't say the
  operator's network is unsafe.

## Releasing (maintainers)

Bump `version` in `pyproject.toml` and `src/ltdscheck/__init__.py`, move *Unreleased* in
`CHANGELOG.md` under the new version, then `git tag vX.Y.Z && git push origin vX.Y.Z`.

Three things are off until switched on in the repository settings:

- **Web version:** Settings > Pages > Source: GitHub Actions, then a repository variable `PUBLISH_WEB` = `true`.
- **PyPI:** a trusted publisher on pypi.org (workflow `release.yml`, environment `pypi`), then a repository
  variable `PUBLISH_PYPI` = `true`.
- **NGED downloads:** a repository secret `NGED_API_TOKEN` for the weekly real-data job.
