import math
from typing import List


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the incomplete beta function."""
    max_iter = 200
    eps = 3e-14
    fpmin = 1e-300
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


def regularized_incomplete_beta(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    ln_beta = math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    front = math.exp(a * math.log(x) + b * math.log(1.0 - x) - ln_beta)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def student_t_two_tailed_p(t_stat: float, df: int) -> float:
    if df <= 0:
        return 1.0
    x = df / (df + t_stat * t_stat)
    p = regularized_incomplete_beta(df / 2.0, 0.5, x)
    return max(0.0, min(1.0, p))


def t_critical_95(df: int) -> float:
    """Two-sided 95% critical value via bisection on the t survival function."""
    if df <= 0:
        return 1.96
    lo, hi = 0.0, 30.0
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if student_t_two_tailed_p(mid, df) > 0.05:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def sign_test_p(n: int) -> float:
    """Two-sided exact sign test when all n paired differences share a sign."""
    return min(1.0, 2.0 * 0.5**n)


def holm_adjust(p_values: dict[str, float]) -> dict[str, float]:
    """Holm step-down adjustment; controls the chance of any false positive in the family."""
    adjusted, running = {}, 0.0
    ordered = sorted(p_values.items(), key=lambda item: item[1])
    for index, (name, p) in enumerate(ordered):
        running = max(running, min(1.0, p * (len(ordered) - index)))
        adjusted[name] = running
    return adjusted


def paired_stats(diffs: List[float]) -> dict:
    """Paired t-test, two-sided at 0.05.

    When every difference is identical the t statistic is undefined (it would report p = 0
    from as few as two pairs), so an exact sign test decides and no interval is given.
    """
    n = len(diffs)
    empty = {
        "mean_diff": round(diffs[0], 4) if n == 1 else None,
        "std_dev": None, "std_error": None, "n": n, "t_stat": None, "p_value": None,
        "significant": False, "winner": "tie", "ci_95": None, "test": None,
    }
    if n < 2:
        return empty

    mean_diff = sum(diffs) / n
    std_dev = (sum((d - mean_diff) ** 2 for d in diffs) / (n - 1)) ** 0.5
    std_error = std_dev / (n ** 0.5)
    df = n - 1

    if std_dev < 1e-12:
        test, t_stat, ci = "sign", None, None
        p_value = sign_test_p(n) if abs(mean_diff) > 1e-12 else 1.0
    else:
        test = "paired_t"
        t_stat = round(mean_diff / std_error, 4)
        p_value = student_t_two_tailed_p(mean_diff / std_error, df)
        margin = t_critical_95(df) * std_error
        ci = [round(mean_diff - margin, 4), round(mean_diff + margin, 4)]

    significant = p_value < 0.05
    return {
        "mean_diff": round(mean_diff, 4),
        "std_dev": round(std_dev, 4),
        "std_error": round(std_error, 4),
        "n": n,
        "t_stat": t_stat,
        "p_value": round(p_value, 6),
        "significant": significant,
        "winner": ("a" if mean_diff > 0 else "b") if significant else "tie",
        "ci_95": ci,
        "test": test,
    }
