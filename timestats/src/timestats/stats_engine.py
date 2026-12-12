"""Pure-Python statistical, econometric, and time-series engine for TimeStats."""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any


# ---------------------------------------------------------------------------
# Special Mathematical Functions (Normal, Student-t, Chi-Square)
# ---------------------------------------------------------------------------

def norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def norm_ppf(p: float) -> float:
    """Acklam's rational approximation for inverse standard normal CDF."""
    if p <= 0.0:
        return -math.inf
    if p >= 1.0:
        return math.inf
    if p == 0.5:
        return 0.0

    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )
    p_low = 0.02425
    p_high = 1.0 - p_low

    if p < p_low:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    if p <= p_high:
        q = p - 0.5
        r = q * q
        return (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
        ) / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
        (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
    )


def _betacf(a: float, b: float, x: float) -> float:
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def t_cdf(t: float, df: float) -> float:
    if df <= 0:
        return 0.5
    if t == 0.0:
        return 0.5
    x = df / (df + t * t)
    ib = betainc(df / 2.0, 0.5, x)
    return 1.0 - 0.5 * ib if t > 0 else 0.5 * ib


def t_two_sided_p(t: float, df: float) -> float:
    if df <= 0 or math.isnan(t):
        return 1.0
    x = df / (df + t * t)
    return max(0.0, min(1.0, betainc(df / 2.0, 0.5, x)))


def t_ppf(p: float, df: float) -> float:
    if p <= 0.0:
        return -math.inf
    if p >= 1.0:
        return math.inf
    if p == 0.5:
        return 0.0
    if p < 0.5:
        return -t_ppf(1.0 - p, df)
    lo = 0.0
    hi = max(5.0, abs(norm_ppf(p)) * 4.0)
    while t_cdf(hi, df) < p and hi < 1e6:
        hi *= 2.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def gammainc_upper(a: float, x: float) -> float:
    """Regularized upper incomplete gamma Q(a, x) = 1 - P(a, x)."""
    if x <= 0.0:
        return 1.0
    if a <= 0.0:
        return 0.0
    gln = math.lgamma(a)
    if x < a + 1.0:
        # Series for P(a, x)
        ap = a
        term = 1.0 / a
        total = term
        for _ in range(300):
            ap += 1.0
            term *= x / ap
            total += term
            if abs(term) < abs(total) * 3e-12:
                break
        p_val = total * math.exp(-x + a * math.log(x) - gln)
        return max(0.0, min(1.0, 1.0 - p_val))
    # Lentz continued fraction for Q(a, x)
    fpmin = 1e-300
    b = x + 1.0 - a
    c = 1.0 / fpmin
    d = 1.0 / b if abs(b) > fpmin else 1.0 / fpmin
    h = d
    for i in range(1, 300):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < fpmin:
            d = fpmin
        c = b + an / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-12:
            break
    return max(0.0, min(1.0, math.exp(-x + a * math.log(x) - gln) * h))


def chi2_sf(x: float, df: float) -> float:
    if x <= 0.0:
        return 1.0
    if df <= 0.0:
        return 0.0
    return gammainc_upper(df / 2.0, x / 2.0)


# ---------------------------------------------------------------------------
# Descriptive Statistics & Distribution Fitting
# ---------------------------------------------------------------------------

def percentile_sorted(sorted_vals: list[float], q: float) -> float:
    """Linear-interpolation quantile (R type-7 / NumPy linear default)."""
    n = len(sorted_vals)
    if n == 0:
        return 0.0
    if n == 1:
        return sorted_vals[0]
    pos = (n - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


@dataclass
class DescriptiveSummary:
    n: int
    total: float
    mean: float
    trimmed_mean_10: float
    se: float
    sd: float
    variance: float
    cv: float
    mad: float
    minimum: float
    q1: float
    median: float
    q3: float
    iqr: float
    p90: float
    p95: float
    p99: float
    maximum: float
    value_range: float
    skewness: float
    excess_kurtosis: float
    ci95_mean_lo: float
    ci95_mean_hi: float
    ci95_median_lo: float
    ci95_median_hi: float


def compute_descriptive(values: list[float], bootstrap_reps: int = 400) -> DescriptiveSummary:
    n = len(values)
    if n == 0:
        return DescriptiveSummary(
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
        )

    s = sorted(float(v) for v in values)
    total = sum(s)
    mean = total / n

    trim_k = int(math.floor(0.10 * n))
    trimmed = s[trim_k : n - trim_k] if (n - 2 * trim_k) > 0 else s
    trimmed_mean = sum(trimmed) / len(trimmed)

    if n > 1:
        ss = sum((x - mean) ** 2 for x in s)
        var = ss / (n - 1)
        sd = math.sqrt(var)
        se = sd / math.sqrt(n)
    else:
        var = 0.0
        sd = 0.0
        se = 0.0

    cv = (sd / mean) if mean > 0 else 0.0
    q1 = percentile_sorted(s, 0.25)
    med = percentile_sorted(s, 0.50)
    q3 = percentile_sorted(s, 0.75)
    iqr = q3 - q1
    p90 = percentile_sorted(s, 0.90)
    p95 = percentile_sorted(s, 0.95)
    p99 = percentile_sorted(s, 0.99)

    abs_devs = sorted(abs(x - med) for x in s)
    mad = percentile_sorted(abs_devs, 0.50) * 1.4826  # Consistent for normal

    # Sample skewness (G1) & excess kurtosis (G2)
    if n >= 3 and sd > 0:
        m3 = sum(((x - mean) / sd) ** 3 for x in s)
        skew = (n / ((n - 1) * (n - 2))) * m3
    else:
        skew = 0.0

    if n >= 4 and sd > 0:
        m4 = sum(((x - mean) / sd) ** 4 for x in s)
        kurt = (
            (n * (n + 1)) / ((n - 1) * (n - 2) * (n - 3)) * m4
            - 3.0 * ((n - 1) ** 2) / ((n - 2) * (n - 3))
        )
    else:
        kurt = 0.0

    if n > 1 and se > 0:
        t_crit = t_ppf(0.975, n - 1)
        ci_lo = mean - t_crit * se
        ci_hi = mean + t_crit * se
    else:
        ci_lo = mean
        ci_hi = mean

    # Deterministic seeded bootstrap CI for median
    if n >= 3:
        rng = random.Random(42)
        boot_meds: list[float] = []
        for _ in range(bootstrap_reps):
            sample = sorted(s[rng.randrange(n)] for _ in range(n))
            boot_meds.append(percentile_sorted(sample, 0.5))
        boot_meds.sort()
        med_lo = percentile_sorted(boot_meds, 0.025)
        med_hi = percentile_sorted(boot_meds, 0.975)
    else:
        med_lo, med_hi = med, med

    return DescriptiveSummary(
        n=n,
        total=total,
        mean=mean,
        trimmed_mean_10=trimmed_mean,
        se=se,
        sd=sd,
        variance=var,
        cv=cv,
        mad=mad,
        minimum=s[0],
        q1=q1,
        median=med,
        q3=q3,
        iqr=iqr,
        p90=p90,
        p95=p95,
        p99=p99,
        maximum=s[-1],
        value_range=s[-1] - s[0],
        skewness=skew,
        excess_kurtosis=kurt,
        ci95_mean_lo=ci_lo,
        ci95_mean_hi=ci_hi,
        ci95_median_lo=med_lo,
        ci95_median_hi=med_hi,
    )


def shannon_entropy(totals: list[float]) -> dict[str, float]:
    pos = [float(v) for v in totals if v > 0]
    k = len(pos)
    if k == 0:
        return {"entropy_bits": 0.0, "max_bits": 0.0, "evenness": 0.0, "perplexity": 0.0, "k": 0}
    total = sum(pos)
    h = -sum((v / total) * math.log2(v / total) for v in pos)
    h_max = math.log2(k) if k > 1 else 0.0
    evenness = (h / h_max) if h_max > 0 else 1.0
    return {
        "entropy_bits": h,
        "max_bits": h_max,
        "evenness": evenness,
        "perplexity": 2.0 ** h,
        "k": float(k),
    }


def gini_coefficient(values: list[float]) -> float:
    pos = sorted(max(0.0, float(v)) for v in values)
    n = len(pos)
    if n == 0:
        return 0.0
    total = sum(pos)
    if total <= 0:
        return 0.0
    weighted = sum((i + 1) * x for i, x in enumerate(pos))
    return max(0.0, min(1.0, (2.0 * weighted) / (n * total) - (n + 1.0) / n))


def lorenz_curve(values: list[float]) -> list[tuple[float, float]]:
    pos = sorted(max(0.0, float(v)) for v in values)
    n = len(pos)
    if n == 0 or sum(pos) <= 0:
        return [(0.0, 0.0), (1.0, 1.0)]
    total = sum(pos)
    pts = [(0.0, 0.0)]
    cum = 0.0
    for i, x in enumerate(pos, start=1):
        cum += x
        pts.append((i / n, cum / total))
    return pts


def gaussian_kde(
    values: list[float], grid_points: int = 100, log_transform: bool = False
) -> tuple[list[float], list[float], float]:
    """Return (grid_x, density_y, bandwidth) using Silverman's rule of thumb."""
    pts = [math.log1p(max(0.0, v)) if log_transform else float(v) for v in values]
    n = len(pts)
    if n < 2:
        return ([], [], 0.0)
    s = sorted(pts)
    mean = sum(s) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in s) / (n - 1))
    iqr = percentile_sorted(s, 0.75) - percentile_sorted(s, 0.25)
    sigma = min(sd, iqr / 1.34) if (sd > 0 and iqr > 0) else max(sd, iqr / 1.34, 1e-3)
    h = 0.9 * sigma * (n ** (-0.2))
    if h <= 1e-6:
        h = 0.1
    lo = max(0.0, s[0] - 0.5 * h) if not log_transform else s[0] - 0.5 * h
    hi = s[-1] + 0.5 * h
    if hi <= lo:
        hi = lo + 1.0
    step = (hi - lo) / (grid_points - 1)
    inv_norm = 1.0 / (n * h * math.sqrt(2.0 * math.pi))
    gx: list[float] = []
    gy: list[float] = []
    # Subsample cleanly if n is huge (>3000) so UI stays instant
    sample = s if n <= 2500 else [s[int(i * (n - 1) / 2499)] for i in range(2500)]
    inv_norm = 1.0 / (len(sample) * h * math.sqrt(2.0 * math.pi))
    for i in range(grid_points):
        x = lo + i * step
        d = sum(math.exp(-0.5 * ((x - xi) / h) ** 2) for xi in sample) * inv_norm
        gx.append(x)
        gy.append(d)
    return gx, gy, h


def ecdf_and_survival(values: list[float]) -> dict[str, Any]:
    """Return ECDF, Kaplan-Meier survival S(t)=P(T>t), and Exponential/Log-Normal fits."""
    pos = sorted(max(0.01, float(v)) for v in values)
    n = len(pos)
    if n == 0:
        return {"t": [], "ecdf": [], "survival": [], "exp_surv": [], "lognorm_surv": [], "lambda": 0.0}

    # Downsample unique sorted points to <=150 for crisp vector plotting
    t_vals: list[float] = []
    ecdf_vals: list[float] = []
    surv_vals: list[float] = []
    for idx, x in enumerate(pos, start=1):
        if idx == n or pos[idx] != x:
            t_vals.append(x)
            cdf = idx / n
            ecdf_vals.append(cdf)
            surv_vals.append(1.0 - cdf)

    if len(t_vals) > 160:
        idxs = [int(i * (len(t_vals) - 1) / 159) for i in range(160)]
        t_vals = [t_vals[i] for i in idxs]
        ecdf_vals = [ecdf_vals[i] for i in idxs]
        surv_vals = [surv_vals[i] for i in idxs]

    mean_t = sum(pos) / n
    lam = (1.0 / mean_t) if mean_t > 0 else 0.0
    exp_surv = [math.exp(-lam * t) for t in t_vals]

    logs = [math.log(x) for x in pos]
    mu_ln = sum(logs) / n
    sd_ln = math.sqrt(sum((lx - mu_ln) ** 2 for lx in logs) / max(1, n - 1)) if n > 1 else 1.0
    if sd_ln <= 1e-6:
        sd_ln = 1.0
    lognorm_surv = [1.0 - norm_cdf((math.log(t) - mu_ln) / sd_ln) for t in t_vals]

    return {
        "t": t_vals,
        "ecdf": ecdf_vals,
        "survival": surv_vals,
        "exp_surv": exp_surv,
        "lognorm_surv": lognorm_surv,
        "lambda": lam,
        "mu_ln": mu_ln,
        "sd_ln": sd_ln,
    }


def jarque_bera_test(values: list[float]) -> dict[str, float]:
    """Jarque-Bera test of normality against chi-square(df=2)."""
    n = len(values)
    if n < 3:
        return {"jb_stat": 0.0, "p_value": 1.0, "skewness": 0.0, "kurtosis": 3.0}
    xs = [float(v) for v in values]
    mean = sum(xs) / n
    m2 = sum((x - mean) ** 2 for x in xs) / n
    if m2 <= 1e-18:
        return {"jb_stat": 0.0, "p_value": 1.0, "skewness": 0.0, "kurtosis": 3.0}
    m3 = sum((x - mean) ** 3 for x in xs) / n
    m4 = sum((x - mean) ** 4 for x in xs) / n
    skew = m3 / (m2 ** 1.5)
    kurt = m4 / (m2 * m2)
    jb = (n / 6.0) * (skew * skew + ((kurt - 3.0) ** 2) / 4.0)
    p = chi2_sf(jb, 2.0)
    return {"jb_stat": jb, "p_value": p, "skewness": skew, "kurtosis": kurt}


def kolmogorov_smirnov_normality(values: list[float]) -> dict[str, float]:
    """One-sample Kolmogorov-Smirnov goodness-of-fit against fitted Normal(mu, sd)."""
    n = len(values)
    if n < 3:
        return {"ks_d": 0.0, "p_value": 1.0}
    s = sorted(float(v) for v in values)
    mu = sum(s) / n
    var = sum((x - mu) ** 2 for x in s) / (n - 1)
    sd = math.sqrt(var)
    if sd <= 1e-18:
        return {"ks_d": 0.0, "p_value": 1.0}
    d_max = 0.0
    for i, x in enumerate(s, start=1):
        cdf = norm_cdf((x - mu) / sd)
        d_plus = abs(i / n - cdf)
        d_minus = abs(cdf - (i - 1) / n)
        if d_plus > d_max:
            d_max = d_plus
        if d_minus > d_max:
            d_max = d_minus
    # Stephens asymptotic Kolmogorov survival approximation
    en = math.sqrt(n)
    lam = (en + 0.12 + 0.11 / en) * d_max
    if lam <= 0.0:
        p = 1.0
    else:
        total = 0.0
        for k in range(1, 100):
            term = ((-1) ** (k - 1)) * math.exp(-2.0 * (k * k) * (lam * lam))
            total += term
            if abs(term) < 1e-12:
                break
        p = max(0.0, min(1.0, 2.0 * total))
    return {"ks_d": d_max, "p_value": p}


def qq_plot_data(values: list[float], log_normal: bool = True) -> dict[str, Any]:
    """Compute theoretical vs sample quantiles, R^2, and Jarque-Bera / KS normality p-values."""
    pts = [math.log(max(0.1, v)) if log_normal else float(v) for v in values]
    n = len(pts)
    if n < 3:
        return {
            "theoretical": [],
            "sample": [],
            "r2": 0.0,
            "slope": 1.0,
            "intercept": 0.0,
            "jb_stat": 0.0,
            "jb_p": 1.0,
            "ks_d": 0.0,
            "ks_p": 1.0,
            "n": n,
        }
    jb = jarque_bera_test(pts)
    ks = kolmogorov_smirnov_normality(pts)
    s = sorted(pts)
    # Limit to <= 300 quantile points
    if n > 300:
        sample = [s[int(i * (n - 1) / 299)] for i in range(300)]
    else:
        sample = s
    m = len(sample)
    theo = [norm_ppf((i + 0.5) / m) for i in range(m)]
    corr = correlation_analysis(theo, sample)
    return {
        "theoretical": theo,
        "sample": sample,
        "r2": corr["pearson_r"] ** 2,
        "slope": corr["ols_slope"],
        "intercept": corr["ols_intercept"],
        "jb_stat": jb["jb_stat"],
        "jb_p": jb["p_value"],
        "ks_d": ks["ks_d"],
        "ks_p": ks["p_value"],
        "n": n,
    }


# ---------------------------------------------------------------------------
# Time Series, Circadian Heatmap & Markov Transitions
# ---------------------------------------------------------------------------

def circadian_heatmap(sessions: list[dict[str, Any]], metric: str = "active_sec") -> list[list[float]]:
    """Return 7x24 matrix [weekday 0=Mon..6=Sun][hour 0..23] in minutes."""
    grid = [[0.0 for _ in range(24)] for _ in range(7)]
    for s in sessions:
        st = float(s["start_ts"])
        en = float(s["end_ts"])
        if en <= st:
            continue
        val_total = float(s.get(metric, s["duration_sec"]))
        total_wall = max(1e-6, en - st)
        rate = val_total / total_wall

        cur = st
        while cur < en:
            dt_cur = datetime.fromtimestamp(cur)
            next_hour = dt_cur.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
            nxt = min(en, next_hour.timestamp())
            seg_sec = (nxt - cur) * rate
            grid[dt_cur.weekday()][dt_cur.hour] += seg_sec / 60.0
            cur = nxt if nxt > cur else en
    return grid


def split_session_by_local_day(
    session: dict[str, Any], metric: str = "active_sec"
) -> list[tuple[str, float]]:
    """Split a session proportionally across local calendar days, returning [(YYYY-MM-DD, minutes)]."""
    st = float(session["start_ts"])
    en = float(session["end_ts"])
    val_total = float(session.get(metric, session["duration_sec"]))
    if en <= st or val_total <= 0.0:
        return []
    total_wall = max(1e-6, en - st)
    rate = val_total / total_wall
    slices: list[tuple[str, float]] = []
    cur = st
    while cur < en:
        dt_cur = datetime.fromtimestamp(cur)
        next_midnight = (
            dt_cur.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        ).timestamp()
        if next_midnight <= cur:
            next_midnight = cur + 86400.0
        nxt = min(en, next_midnight)
        seg_sec = (nxt - cur) * rate
        slices.append((dt_cur.strftime("%Y-%m-%d"), seg_sec / 60.0))
        cur = nxt if nxt > cur else en
    return slices


def daily_series(
    sessions: list[dict[str, Any]],
    start_ts: float | None,
    end_ts: float | None,
    metric: str = "active_sec",
) -> dict[str, Any]:
    """Compute daily totals (minutes), 7-day SMA, and OLS trend line with midnight splitting."""
    by_day: dict[str, float] = defaultdict(float)
    by_day_sessions: dict[str, int] = defaultdict(int)
    for s in sessions:
        slices = split_session_by_local_day(s, metric=metric)
        if not slices:
            st = float(s["start_ts"])
            day_str = datetime.fromtimestamp(st).strftime("%Y-%m-%d")
            val = float(s.get(metric, s["duration_sec"]))
            if val > 0:
                by_day[day_str] += val / 60.0
                by_day_sessions[day_str] += 1
            continue
        for day_str, mins in slices:
            by_day[day_str] += mins
            by_day_sessions[day_str] += 1

    if not by_day and start_ts is None:
        return {"dates": [], "minutes": [], "sma7": [], "sessions": [], "trend": None}

    if start_ts is not None and end_ts is not None:
        d0 = datetime.fromtimestamp(start_ts).date()
        d1 = datetime.fromtimestamp(end_ts).date()
    else:
        keys = sorted(by_day.keys())
        d0 = datetime.strptime(keys[0], "%Y-%m-%d").date()
        d1 = datetime.strptime(keys[-1], "%Y-%m-%d").date()

    # Cap empty leading span if huge all-time span
    if (d1 - d0).days > 365 and by_day:
        first_data = datetime.strptime(min(by_day.keys()), "%Y-%m-%d").date()
        d0 = max(d0, first_data)

    dates: list[str] = []
    minutes: list[float] = []
    sess_counts: list[int] = []
    cur = d0
    while cur <= d1:
        ds = cur.strftime("%Y-%m-%d")
        dates.append(ds)
        minutes.append(by_day.get(ds, 0.0))
        sess_counts.append(by_day_sessions.get(ds, 0))
        cur += timedelta(days=1)

    sma7: list[float] = []
    for i in range(len(minutes)):
        lo = max(0, i - 6)
        win = minutes[lo : i + 1]
        sma7.append(sum(win) / len(win))

    trend = None
    if len(minutes) >= 3:
        x = [float(i) for i in range(len(minutes))]
        corr = correlation_analysis(x, minutes)
        trend = {
            "slope_min_per_day": corr["ols_slope"],
            "intercept": corr["ols_intercept"],
            "r2": corr["pearson_r"] ** 2,
            "p_value": corr["pearson_p"],
        }

    return {
        "dates": dates,
        "minutes": minutes,
        "sma7": sma7,
        "sessions": sess_counts,
        "trend": trend,
    }


def acf(series: list[float], max_lag: int = 14) -> dict[str, Any]:
    n = len(series)
    if n < 4:
        return {"lags": [], "acf": [], "ci_bound": 0.0}
    mean = sum(series) / n
    denom = sum((x - mean) ** 2 for x in series)
    if denom <= 0:
        return {"lags": list(range(1, min(max_lag, n - 1) + 1)), "acf": [0.0] * min(max_lag, n - 1), "ci_bound": 1.96 / math.sqrt(n)}
    lags = list(range(1, min(max_lag, n - 1) + 1))
    vals: list[float] = []
    for k in lags:
        num = sum((series[t] - mean) * (series[t - k] - mean) for t in range(k, n))
        vals.append(num / denom)
    return {"lags": lags, "acf": vals, "ci_bound": 1.96 / math.sqrt(n)}


def pacf(series: list[float], max_lag: int = 14) -> dict[str, Any]:
    """Sample Partial Autocorrelation Function (PACF) via Durbin-Levinson recursion."""
    acf_res = acf(series, max_lag=max_lag)
    lags = acf_res["lags"]
    r = acf_res["acf"]
    ci = acf_res["ci_bound"]
    if not lags:
        return {"lags": [], "pacf": [], "ci_bound": 0.0}

    k_max = len(lags)
    phi: list[list[float]] = [[0.0] * (k_max + 1) for _ in range(k_max + 1)]
    pacf_vals: list[float] = []

    for k in range(1, k_max + 1):
        rk = r[k - 1]
        if k == 1:
            phi_kk = rk
        else:
            num = rk - sum(phi[k - 1][j] * r[k - j - 1] for j in range(1, k))
            den = 1.0 - sum(phi[k - 1][j] * r[j - 1] for j in range(1, k))
            phi_kk = (num / den) if abs(den) > 1e-12 else 0.0
        phi_kk = max(-1.0, min(1.0, phi_kk))
        phi[k][k] = phi_kk
        for j in range(1, k):
            phi[k][j] = phi[k - 1][j] - phi_kk * phi[k - 1][k - j]
        pacf_vals.append(phi_kk)

    return {"lags": lags, "pacf": pacf_vals, "ci_bound": ci}


def transition_matrix(
    sessions: list[dict[str, Any]], by: str = "app", top_k: int = 8
) -> dict[str, Any]:
    """Build Markov transition matrix P_ij between consecutive apps or domains."""
    seq: list[str] = []
    totals: Counter[str] = Counter()
    for s in sessions:
        if by == "domain":
            lbl = s.get("site_domain")
            if not lbl:
                continue
        else:
            lbl = s.get("app_display") or s.get("app_name") or "Unknown"
        seq.append(str(lbl))
        totals[str(lbl)] += float(s.get("active_sec", s["duration_sec"]))

    if len(seq) < 2:
        return {"labels": [], "probs": [], "counts": [], "stationary": [], "switch_count": 0, "switches_per_hour": 0.0}

    top_labels = [k for k, _ in totals.most_common(top_k)]
    top_set = set(top_labels)
    idx_map = {lbl: i for i, lbl in enumerate(top_labels)}
    k = len(top_labels)
    counts = [[0 for _ in range(k)] for _ in range(k)]

    switches = 0
    for a, b in zip(seq[:-1], seq[1:]):
        if a != b:
            switches += 1
        if a in top_set and b in top_set:
            counts[idx_map[a]][idx_map[b]] += 1

    probs = [[0.0 for _ in range(k)] for _ in range(k)]
    for i in range(k):
        row_sum = sum(counts[i])
        if row_sum > 0:
            for j in range(k):
                probs[i][j] = counts[i][j] / row_sum
        else:
            probs[i][i] = 1.0

    # Stationary distribution via power iteration
    pi = [1.0 / k for _ in range(k)]
    for _ in range(80):
        nxt = [sum(pi[i] * probs[i][j] for i in range(k)) for j in range(k)]
        s_nxt = sum(nxt)
        if s_nxt > 0:
            pi = [v / s_nxt for v in nxt]

    total_active_hrs = sum(float(s.get("active_sec", s["duration_sec"])) for s in sessions) / 3600.0
    sph = (switches / total_active_hrs) if total_active_hrs > 0 else 0.0

    return {
        "labels": top_labels,
        "counts": counts,
        "probs": probs,
        "stationary": pi,
        "switch_count": switches,
        "switches_per_hour": sph,
    }


# ---------------------------------------------------------------------------
# Inferential Hypothesis Tests & Correlation Lab
# ---------------------------------------------------------------------------

def welch_t_test(a: list[float], b: list[float]) -> dict[str, float]:
    n1, n2 = len(a), len(b)
    if n1 < 2 or n2 < 2:
        return {
            "t_stat": 0.0,
            "df": 0.0,
            "p_value": 1.0,
            "mean_a": sum(a) / n1 if n1 else 0.0,
            "mean_b": sum(b) / n2 if n2 else 0.0,
            "diff": 0.0,
            "ci95_lo": 0.0,
            "ci95_hi": 0.0,
            "cohens_d": 0.0,
            "hedges_g": 0.0,
        }
    m1 = sum(a) / n1
    m2 = sum(b) / n2
    v1 = sum((x - m1) ** 2 for x in a) / (n1 - 1)
    v2 = sum((x - m2) ** 2 for x in b) / (n2 - 1)
    se2 = v1 / n1 + v2 / n2
    diff = m1 - m2
    if se2 <= 1e-18:
        return {
            "t_stat": 0.0,
            "df": float(n1 + n2 - 2),
            "p_value": 1.0,
            "mean_a": m1,
            "mean_b": m2,
            "diff": diff,
            "ci95_lo": diff,
            "ci95_hi": diff,
            "cohens_d": 0.0,
            "hedges_g": 0.0,
        }
    se = math.sqrt(se2)
    t_stat = diff / se
    num = se2 * se2
    den = ((v1 / n1) ** 2) / (n1 - 1) + ((v2 / n2) ** 2) / (n2 - 1)
    df = num / den if den > 0 else float(n1 + n2 - 2)
    p_val = t_two_sided_p(t_stat, df)
    t_crit = t_ppf(0.975, df)
    ci_lo = diff - t_crit * se
    ci_hi = diff + t_crit * se

    pooled_sd = math.sqrt(((n1 - 1) * v1 + (n2 - 1) * v2) / (n1 + n2 - 2))
    d = (diff / pooled_sd) if pooled_sd > 0 else 0.0
    j_corr = 1.0 - (3.0 / (4.0 * (n1 + n2) - 9.0)) if (n1 + n2) > 2 else 1.0
    return {
        "t_stat": t_stat,
        "df": df,
        "p_value": p_val,
        "mean_a": m1,
        "mean_b": m2,
        "diff": diff,
        "ci95_lo": ci_lo,
        "ci95_hi": ci_hi,
        "cohens_d": d,
        "hedges_g": d * j_corr,
    }


def _average_ranks(combined: list[tuple[float, int]]) -> tuple[list[float], float]:
    """Return average ranks and tie correction sum(t^3 - t)."""
    sorted_c = sorted(combined, key=lambda item: item[0])
    n = len(sorted_c)
    ranks = [0.0] * n
    tie_sum = 0.0
    i = 0
    while i < n:
        j = i + 1
        while j < n and sorted_c[j][0] == sorted_c[i][0]:
            j += 1
        avg_rank = 0.5 * ((i + 1) + j)
        for k in range(i, j):
            ranks[k] = avg_rank
        t_cnt = j - i
        if t_cnt > 1:
            tie_sum += float(t_cnt ** 3 - t_cnt)
        i = j
    return ranks, tie_sum


def mann_whitney_u(a: list[float], b: list[float]) -> dict[str, float]:
    n1, n2 = len(a), len(b)
    if n1 == 0 or n2 == 0:
        return {"u1": 0.0, "u2": 0.0, "z": 0.0, "p_value": 1.0, "rank_biserial": 0.0, "cliffs_delta": 0.0}

    combined = [(float(x), 0) for x in a] + [(float(y), 1) for y in b]
    sorted_c = sorted(combined, key=lambda item: item[0])
    ranks, tie_sum = _average_ranks(combined)

    r1 = sum(ranks[i] for i, (_, grp) in enumerate(sorted_c) if grp == 0)
    u1 = r1 - n1 * (n1 + 1) / 2.0
    u2 = n1 * n2 - u1
    n = n1 + n2
    mu_u = n1 * n2 / 2.0
    tie_term = tie_sum / (n * (n - 1)) if n > 1 else 0.0
    var_u = (n1 * n2 / 12.0) * ((n + 1) - tie_term)
    if var_u <= 0:
        z = 0.0
        p = 1.0
    else:
        sd_u = math.sqrt(var_u)
        # Continuity correction
        diff_u = abs(u1 - mu_u) - 0.5
        z = (max(0.0, diff_u) / sd_u) * (1.0 if u1 >= mu_u else -1.0)
        p = 2.0 * (1.0 - norm_cdf(abs(z)))

    # Rank-biserial correlation & Cliff's delta (equivalent to (u1 - u2)/(n1*n2))
    cliffs_delta = (u1 - u2) / (n1 * n2)
    return {
        "u1": u1,
        "u2": u2,
        "z": z,
        "p_value": max(0.0, min(1.0, p)),
        "rank_biserial": cliffs_delta,
        "cliffs_delta": cliffs_delta,
    }


def chi_square_independence(table: list[list[float]]) -> dict[str, float]:
    r = len(table)
    c = len(table[0]) if r else 0
    if r < 2 or c < 2:
        return {"chi2": 0.0, "df": 0.0, "p_value": 1.0, "cramers_v": 0.0}
    row_sums = [sum(row) for row in table]
    col_sums = [sum(table[i][j] for i in range(r)) for j in range(c)]
    total = sum(row_sums)
    if total <= 0:
        return {"chi2": 0.0, "df": 0.0, "p_value": 1.0, "cramers_v": 0.0}
    chi2 = 0.0
    for i in range(r):
        for j in range(c):
            exp = row_sums[i] * col_sums[j] / total
            if exp > 0:
                chi2 += ((table[i][j] - exp) ** 2) / exp
    df = float((r - 1) * (c - 1))
    p = chi2_sf(chi2, df)
    min_dim = min(r - 1, c - 1)
    v = math.sqrt(chi2 / (total * min_dim)) if (total > 0 and min_dim > 0) else 0.0
    return {"chi2": chi2, "df": df, "p_value": p, "cramers_v": v}


def _ranks_simple(vals: list[float]) -> list[float]:
    n = len(vals)
    indexed = sorted(enumerate(vals), key=lambda x: x[1])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i + 1
        while j < n and indexed[j][1] == indexed[i][1]:
            j += 1
        avg_r = 0.5 * ((i + 1) + j)
        for k in range(i, j):
            ranks[indexed[k][0]] = avg_r
        i = j
    return ranks


def correlation_analysis(x: list[float], y: list[float]) -> dict[str, float]:
    n = min(len(x), len(y))
    if n < 3:
        return {
            "n": float(n),
            "pearson_r": 0.0,
            "pearson_p": 1.0,
            "spearman_rho": 0.0,
            "spearman_p": 1.0,
            "ols_slope": 0.0,
            "ols_intercept": 0.0,
        }
    xs = [float(v) for v in x[:n]]
    ys = [float(v) for v in y[:n]]
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((xi - mx) ** 2 for xi in xs)
    syy = sum((yi - my) ** 2 for yi in ys)
    sxy = sum((xi - mx) * (yi - my) for xi, yi in zip(xs, ys))

    if sxx <= 0 or syy <= 0:
        r = 0.0
        p_r = 1.0
        slope = 0.0
        intercept = my
    else:
        r = max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))
        slope = sxy / sxx
        intercept = my - slope * mx
        if abs(r) >= 1.0 - 1e-12:
            p_r = 0.0
        else:
            t_r = r * math.sqrt((n - 2) / (1.0 - r * r))
            p_r = t_two_sided_p(t_r, n - 2)

    rx = _ranks_simple(xs)
    ry = _ranks_simple(ys)
    mrx = sum(rx) / n
    mry = sum(ry) / n
    srxx = sum((a - mrx) ** 2 for a in rx)
    sryy = sum((b - mry) ** 2 for b in ry)
    srxy = sum((a - mrx) * (b - mry) for a, b in zip(rx, ry))
    if srxx <= 0 or sryy <= 0:
        rho = 0.0
        p_rho = 1.0
    else:
        rho = max(-1.0, min(1.0, srxy / math.sqrt(srxx * sryy)))
        if abs(rho) >= 1.0 - 1e-12:
            p_rho = 0.0
        else:
            t_rho = rho * math.sqrt((n - 2) / (1.0 - rho * rho))
            p_rho = t_two_sided_p(t_rho, n - 2)

    return {
        "n": float(n),
        "pearson_r": r,
        "pearson_p": p_r,
        "spearman_rho": rho,
        "spearman_p": p_rho,
        "ols_slope": slope,
        "ols_intercept": intercept,
    }


def log_rank_test(a: list[float], b: list[float]) -> dict[str, float]:
    """Mantel-Cox two-sample log-rank test comparing session survival curves S_A(t) vs S_B(t)."""
    n1, n2 = len(a), len(b)
    if n1 == 0 or n2 == 0:
        return {"chi2": 0.0, "df": 1.0, "p_value": 1.0, "hazard_ratio": 1.0, "obs_a": 0.0, "exp_a": 0.0}

    counts_a = Counter(round(float(x), 6) for x in a)
    counts_b = Counter(round(float(y), 6) for y in b)
    all_times = sorted(set(counts_a.keys()) | set(counts_b.keys()))

    at_risk_a = n1
    at_risk_b = n2
    obs_a = 0.0
    exp_a = 0.0
    obs_b = 0.0
    exp_b = 0.0
    var_sum = 0.0

    for t in all_times:
        d_a = counts_a.get(t, 0)
        d_b = counts_b.get(t, 0)
        d_tot = d_a + d_b
        n_tot = at_risk_a + at_risk_b
        if n_tot <= 0:
            break
        e_a = at_risk_a * (d_tot / n_tot)
        e_b = at_risk_b * (d_tot / n_tot)
        obs_a += d_a
        exp_a += e_a
        obs_b += d_b
        exp_b += e_b
        if n_tot > 1:
            var_sum += (at_risk_a * at_risk_b * d_tot * (n_tot - d_tot)) / (
                (n_tot * n_tot) * (n_tot - 1)
            )
        at_risk_a -= d_a
        at_risk_b -= d_b

    chi2 = ((obs_a - exp_a) ** 2 / var_sum) if var_sum > 1e-18 else 0.0
    p_val = chi2_sf(chi2, 1.0)
    hr = ((obs_a / exp_a) / (obs_b / exp_b)) if (exp_a > 0 and exp_b > 0 and obs_b > 0) else 1.0
    return {
        "chi2": chi2,
        "df": 1.0,
        "p_value": p_val,
        "hazard_ratio": hr,
        "obs_a": obs_a,
        "exp_a": exp_a,
    }


def compute_goal_adherence(
    sessions: list[dict[str, Any]],
    goals: list[Any],
    ref_date: date | None = None,
    metric: str = "active_sec",
) -> dict[str, Any]:
    """Compute today's goal progress, adherence rate, and current streaks per category goal."""
    if not goals:
        return {"items": [], "adherence_pct": 0.0, "met_today": 0, "total_goals": 0, "best_streak": 0}

    today = ref_date or datetime.now().date()
    day_cat_mins: dict[tuple[str, str], float] = defaultdict(float)
    all_dates: set[date] = set()
    for s in sessions:
        cat = str(s.get("category") or "Other")
        for ds, mins in split_session_by_local_day(s, metric=metric):
            day_cat_mins[(ds, cat)] += mins
            all_dates.add(datetime.strptime(ds, "%Y-%m-%d").date())

    earliest = min(all_dates) if all_dates else today
    items: list[dict[str, Any]] = []
    met_today_cnt = 0
    best_streak = 0

    for g in goals:
        cat = str(getattr(g, "category", None) or g["category"])
        g_type = str(getattr(g, "goal_type", None) or g["goal_type"])
        target = float(getattr(g, "target_minutes", None) or g["target_minutes"])

        today_str = today.strftime("%Y-%m-%d")
        today_min = day_cat_mins.get((today_str, cat), 0.0)
        is_met_today = (today_min >= target) if g_type == "min" else (today_min <= target)
        if is_met_today:
            met_today_cnt += 1

        pct = (today_min / target * 100.0) if target > 0 else 0.0

        # Streak calculation walking backward day by day
        streak = 0
        if g_type == "min":
            # Include today if met; otherwise check starting yesterday so morning doesn't break yesterday's streak
            cur = today if is_met_today else (today - timedelta(days=1))
            while cur >= earliest:
                m = day_cat_mins.get((cur.strftime("%Y-%m-%d"), cat), 0.0)
                if m >= target:
                    streak += 1
                    cur -= timedelta(days=1)
                else:
                    break
        else:
            # Cap ('max'): if exceeded today, streak is 0; otherwise count consecutive compliant days back to earliest
            if is_met_today:
                cur = today
                while cur >= earliest:
                    m = day_cat_mins.get((cur.strftime("%Y-%m-%d"), cat), 0.0)
                    if m <= target:
                        streak += 1
                        cur -= timedelta(days=1)
                    else:
                        break

        best_streak = max(best_streak, streak)
        items.append(
            {
                "category": cat,
                "goal_type": g_type,
                "target_minutes": target,
                "today_minutes": today_min,
                "pct": pct,
                "met_today": is_met_today,
                "streak_days": streak,
            }
        )

    adherence_pct = (met_today_cnt / len(goals)) * 100.0 if goals else 0.0
    return {
        "items": items,
        "adherence_pct": adherence_pct,
        "met_today": met_today_cnt,
        "total_goals": len(goals),
        "best_streak": best_streak,
    }


def format_duration(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    if h > 0:
        return f"{h}h {m:02d}m {s:02d}s"
    if m > 0:
        return f"{m}m {s:02d}s"
    return f"{s}s"


def format_p_value(p: float) -> str:
    if p < 1e-4:
        return f"{p:.2e}"
    return f"{p:.4f}"
