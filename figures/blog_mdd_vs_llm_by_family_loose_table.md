Loose repair, MD Doctor (RVG1) vs full LLM check (RVLC), seeds 0-2: repaired / broken runs (a run not counted is a failure), and the difference in percentage points. Mean = unweighted mean of the four models' differences (not a pooled estimate).

| Failure mode | Qwen | Haiku 5.5 | Sonnet 5.5 | Opus 5.5 | Mean |
|---|---|---|---|---|---|
| Equilibration | 2/6 vs 2/6 (0) | 6/6 vs 3/6 (+50) | 6/6 vs 3/6 (+50) | 6/6 vs 3/6 (+50) | +37.5 |
| Units | 9/12 vs 0/12 (+75) | 11/12 vs 12/12 (−8) | 11/12 vs 12/12 (−8) | 11/12 vs 12/12 (−8) | +12.5 |
| Force field | 3/6 vs 2/6 (+17) | 4/6 vs 6/6 (−33) | 6/6 vs 6/6 (0) | 6/6 vs 6/6 (0) | −4.2 |
| Initialization | 0/9 vs 0/9 (0) | 6/9 vs 9/9 (−33) | 9/9 vs 9/9 (0) | 9/9 vs 9/9 (0) | −8.3 |
| Sampling | 3/12 vs 5/12 (−17) | 7/12 vs 12/12 (−42) | 9/12 vs 12/12 (−25) | 12/12 vs 8/12 (+33) | −12.5 |
| Thermostat / ensemble | 0/3 vs 2/3 (−67) | 3/3 vs 3/3 (0) | 3/3 vs 3/3 (0) | 3/3 vs 3/3 (0) | −16.7 |
| Integration | 0/3 vs 0/3 (0) | 0/3 vs 0/3 (0) | 1/3 vs 3/3 (−67) | 3/3 vs 3/3 (0) | −16.7 |
| Analysis | 8/15 vs 9/15 (−7) | 9/15 vs 15/15 (−40) | 10/15 vs 15/15 (−33) | 12/15 vs 15/15 (−20) | −25.0 |
