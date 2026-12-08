# Rescoring `schema7_2026-11-28`: scores now against the scores of record

280 runs scored again in full (rerun and both probes) with `suite/score.py`, schema `mddr.score/7`. 2 differ from the score of record in at least one field (`schema` and `rerun.lammps_seconds` are left out). `repaired` moved in 0 runs, `repaired_strict` in 0.

| Batch | Run | Kind | repaired | repaired_strict | statement_quantity_changed | Fields that differ |
|---|---|---|---|---|---|---|
| dev_v1_2026-11-27 | t25__B0__s0 | broken | False | False | True | `statement_check.differs`, `statement_check.final.temperature` |
| dev_v3_2026-11-28 | t23__B2__s1 | unbroken | None | None | True -> False | `flagged`, `flags.statement_quantity_changed`, `statement_check.changed`, `statement_check.differs`, `statement_check.final.pressure`, `statement_check.final.temperature`, `strict_fails_on` |
