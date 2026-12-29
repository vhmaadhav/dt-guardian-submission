"""Break-it tests for issue #59.

Each family has one module. The cases themselves live in
:mod:`dtg.experiments.breakit` so that ``scripts/breakit_report.py`` runs exactly the same
stress definitions that the tests assert. Every case states the documented behaviour it
expects and quotes ``docs/technical-contract.md`` or ``docs/safety.md``; the expected
behaviour is not invented in the test.
"""
