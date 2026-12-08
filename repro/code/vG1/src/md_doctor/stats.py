"""Statistics for time series from a simulation: the mean and its standard error when samples are correlated."""
from __future__ import annotations

import math

import numpy as np


def statistical_inefficiency(x) -> float:
    """g = 1 + 2 * sum of the normalised autocorrelation, so that the variance of the mean is g * var / n.

    The sum is cut at the first lag whose autocorrelation is not positive (the initial positive sequence), which
    is the usual estimator for a single short series. g >= 1; g = 1 for independent samples.
    """
    x = np.asarray(x, dtype=float)
    n = x.size
    if n < 4:
        return 1.0
    d = x - x.mean()
    var = float(np.dot(d, d)) / n
    if var <= 0.0:
        return 1.0
    g = 1.0
    for lag in range(1, n // 2):
        c = float(np.dot(d[:-lag], d[lag:])) / ((n - lag) * var)
        if c <= 0.0:
            break
        g += 2.0 * c * (1.0 - lag / n)
    return max(g, 1.0)


def mean_and_sem(x) -> tuple[float, float, float]:
    """(mean, standard error of the mean with correlation taken into account, statistical inefficiency)."""
    x = np.asarray(x, dtype=float)
    n = x.size
    if n == 0:
        return math.nan, math.nan, 1.0
    if n == 1:
        return float(x[0]), math.inf, 1.0
    g = statistical_inefficiency(x)
    sem = float(x.std(ddof=1)) * math.sqrt(g / n)
    return float(x.mean()), sem, g


# -- is the start of a series a transient? ------------------------------------------------------------------------------
TRANSIENT_ALPHA = 1e-4       # family-wise significance of the difference between the start and the second half
TRANSIENT_BIAS_SIGMAS = 4.0  # ... and the start must move the overall mean by more than this many standard errors
TRANSIENT_MIN_ROWS = 8
TRANSIENT_MIN_NEFF = 5.0     # independent samples (plain estimate) the second half must hold for a verdict


def conservative_inefficiency(x) -> float | None:
    """The statistical inefficiency with its small-sample bias taken out to first order, g / (1 - 2 g / n). The
    plain estimate is too small when the series is not much longer than its correlation time. None when it is
    so short (2 g / n >= 0.6) that no correction can be trusted."""
    x = np.asarray(x, dtype=float)
    g = statistical_inefficiency(x)
    if x.size < 4 or 2.0 * g / x.size >= 0.6:
        return None
    return g / (1.0 - 2.0 * g / x.size)


def transient_test(x) -> dict | None:
    """Does the series start with a transient that matters for its mean?

    The second half is the reference: its mean m2 and its standard error se2, with correlation (conservative
    inefficiency). Four prefixes (the first sample, the first 10 %, 25 % and 50 %) are each compared with it by a
    t statistic whose noise comes from the second half only, so a transient in the prefix cannot inflate the
    yardstick, with n_eff - 1 degrees of freedom and a Bonferroni factor of four. The verdict is "transient" when
    one prefix is significant at TRANSIENT_ALPHA and the mean of the whole series differs from m2 by more than
    TRANSIENT_BIAS_SIGMAS * se2: a start that is statistically odd but too short to move the reported mean is not
    a fault.

    Returns None (no verdict) for fewer than TRANSIENT_MIN_ROWS samples, a constant second half, or a second half
    with fewer than TRANSIENT_MIN_NEFF independent samples: a series not much longer than its own correlation
    time cannot tell a transient from a slow fluctuation. Measured on synthetic stationary AR(1) series
    (tests/measure_statistics.py, tests/results/transient_test_synthetic.json): the verdict is "transient" in at
    most 0.1 % of series for lag-1 correlation up to 0.5, at most 0.8 % for 0.8, and 1 to 2.5 % for 0.9 and above
    when the series has 20 to 200 rows; none in 1000 rows or more.
    """
    from scipy import stats as _st

    x = np.asarray(x, dtype=float)
    n = x.size
    if n < TRANSIENT_MIN_ROWS:
        return None
    second = x[n // 2:]
    n2 = second.size
    g2 = conservative_inefficiency(second)
    if g2 is None or n2 / statistical_inefficiency(second) < TRANSIENT_MIN_NEFF:
        return None
    spread = float(second.std(ddof=1))
    if spread <= 0.0:
        return None
    m2 = float(second.mean())
    se2 = spread * math.sqrt(g2 / n2)
    dof = max(1.0, n2 / g2 - 1.0)
    sd_eff = se2 * math.sqrt(n2)                      # per-sample spread, widened for correlation
    prefixes = sorted({1, max(1, math.ceil(0.1 * n)), max(1, math.ceil(0.25 * n)), n // 2})
    best = None
    for k in prefixes:
        m1 = float(x[:k].mean())
        t = (m1 - m2) / math.sqrt(sd_eff ** 2 / k + se2 ** 2)
        p = min(1.0, 2.0 * float(_st.t.sf(abs(t), dof)) * len(prefixes))
        if best is None or p < best["p"]:
            best = {"prefix_rows": k, "t": t, "p": p, "prefix_mean": m1}
    bias = float(x.mean()) - m2
    significant = best["p"] < TRANSIENT_ALPHA
    material = abs(bias) > TRANSIENT_BIAS_SIGMAS * se2
    # where the transient ends: the last row of the first half that is more than 3 spreads from the reference
    outside = np.nonzero(np.abs(x[: n // 2] - m2) > 3.0 * spread)[0]
    end = int(outside[-1]) + 1 if outside.size else 0
    return {"transient": bool(significant and material), "significant": bool(significant), "material": bool(material),
            "rows": int(n), "reference_mean": m2, "reference_sem": se2, "n_eff_reference": n2 / g2, "bias": bias,
            "bias_in_sem": bias / se2, "transient_rows": end, **best}
