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

1. Add a function to `src/ltdscheck/checks.py` that returns `Finding`s, and call it from `run_all`.
2. Give it a code (`AREA-NNN`), a severity (error = data that breaks a study, warning = worth checking,
   info = context) and a plain-English detail that says why it matters.
3. Add the case to the synthetic model in `tests/conftest.py` and a test in `tests/test_checks.py`.
4. Document it in `docs/CHECKS.md` with the threshold and the reason for it.
5. Run it on a real publication and mention the counts in your pull request.

## Rules

- **No network data in the repository.** Operators publish under their own licences; tests use the
  synthetic model. Small extracts for a test need the licence checked first.
- **Plain language in findings.** The reader may be a developer, not a CIM specialist.
- **Be careful with conclusions.** Findings describe the published data; they don't say the
  operator's network is unsafe.

## Releasing (maintainers)

Bump `version` in `pyproject.toml` and `src/ltdscheck/__init__.py`, move *Unreleased* in
`CHANGELOG.md` under the new version, then `git tag vX.Y.Z && git push origin vX.Y.Z`.
