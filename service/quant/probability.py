"""Closed-form price probabilities under geometric Brownian motion (reflection principle)."""
import math
from typing import Optional, Tuple

import numpy as np
from scipy.stats import norm

MINUTES_PER_TRADING_YEAR = 375.0 * 252.0


def touch_probability(spot: float, level: float, sigma_annual: float, t_years: float, mu_annual: float = 0.0) -> float:
    """P(price touches `level` at least once within t_years). Running max/min of a drifted BM:
    P(max X >= b) = N((-b + v t)/(s sqrt t)) + exp(2 v b / s^2) N((-b - v t)/(s sqrt t)),  v = mu - s^2/2."""
    if not (spot and level and spot > 0 and level > 0):
        return 0.0
    if abs(level - spot) / spot < 1e-9:
        return 1.0
    if not (sigma_annual and sigma_annual > 0 and t_years and t_years > 0):
        return 0.0
    b = math.log(level / spot)
    s = sigma_annual
    v = mu_annual - 0.5 * s * s
    st = s * math.sqrt(t_years)
    vt = v * t_years
    try:
        expo = math.exp(min(700.0, 2.0 * v * b / (s * s)))
    except OverflowError:
        expo = float("inf")
    if b > 0:
        p = norm.cdf((-b + vt) / st) + expo * norm.cdf((-b - vt) / st)
    else:
        p = norm.cdf((b - vt) / st) + expo * norm.cdf((b + vt) / st)
    return float(min(1.0, max(0.0, p)))


def prob_above(spot: float, level: float, sigma_annual: float, t_years: float, mu_annual: float = 0.0) -> float:
    """P(S_T > level) for lognormal S_T."""
    if not (spot and level and spot > 0 and level > 0 and sigma_annual and sigma_annual > 0 and t_years and t_years > 0):
        return 1.0 if (spot or 0) > (level or 0) else 0.0
    m = (mu_annual - 0.5 * sigma_annual ** 2) * t_years
    s = sigma_annual * math.sqrt(t_years)
    return float(1.0 - norm.cdf((math.log(level / spot) - m) / s))


def lognormal_range(spot: float, sigma_annual: float, t_years: float, z: float = 1.0) -> Tuple[Optional[float], Optional[float]]:
    if not (spot and sigma_annual and t_years and spot > 0 and sigma_annual > 0 and t_years > 0):
        return None, None
    s = sigma_annual * math.sqrt(t_years)
    return spot * math.exp(-z * s - 0.5 * s * s), spot * math.exp(z * s - 0.5 * s * s)


def minutes_to_years(minutes: float) -> float:
    return max(0.0, float(minutes)) / MINUTES_PER_TRADING_YEAR


def monte_carlo_touch(spot: float, level: float, sigma_annual: float, t_years: float, mu_annual: float = 0.0,
                      n_paths: int = 20000, n_steps: int = 400, seed: int = 7) -> float:
    """Brute-force check of touch_probability (used by tests)."""
    rng = np.random.default_rng(seed)
    dt = t_years / n_steps
    v = (mu_annual - 0.5 * sigma_annual ** 2) * dt
    shocks = rng.standard_normal((n_paths, n_steps)) * sigma_annual * math.sqrt(dt) + v
    paths = spot * np.exp(np.cumsum(shocks, axis=1))
    if level >= spot:
        return float(np.mean(paths.max(axis=1) >= level))
    return float(np.mean(paths.min(axis=1) <= level))
