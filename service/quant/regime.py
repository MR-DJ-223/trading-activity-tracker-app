"""Market-regime analytics: Hurst exponent (R/S), Lo-MacKinlay variance ratio, Kalman local-linear
trend, and a Gaussian Hidden Markov Model (Baum-Welch EM, causal filtered probabilities)."""
import math
from typing import Dict, List, Optional

import numpy as np
from scipy.stats import norm


def hurst_rs(returns: np.ndarray, min_window: int = 8) -> Optional[float]:
    """Rescaled-range Hurst exponent. ~0.5 random walk, >0.55 persistent/trending, <0.45 mean-reverting."""
    x = np.asarray(returns, dtype=float)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 64:
        return None
    windows = np.unique(np.floor(np.logspace(math.log10(min_window), math.log10(n // 2), 12)).astype(int))
    log_w, log_rs = [], []
    for w in windows:
        k = n // w
        if k < 2:
            continue
        chunks = x[: k * w].reshape(k, w)
        dev = chunks - chunks.mean(axis=1, keepdims=True)
        z = np.cumsum(dev, axis=1)
        r = z.max(axis=1) - z.min(axis=1)
        s = chunks.std(axis=1, ddof=0)
        ok = s > 1e-12
        if ok.sum() == 0:
            continue
        log_w.append(math.log(w))
        log_rs.append(math.log(float(np.mean(r[ok] / s[ok]))))
    if len(log_w) < 4:
        return None
    slope = float(np.polyfit(log_w, log_rs, 1)[0])
    return max(0.0, min(1.0, slope))


def variance_ratio(log_prices: np.ndarray, q: int = 5) -> Dict[str, Optional[float]]:
    """VR(q) with the heteroskedasticity-robust z* statistic (Lo & MacKinlay 1988)."""
    p = np.asarray(log_prices, dtype=float)
    p = p[np.isfinite(p)]
    r = np.diff(p)
    t = len(r)
    if t < q * 10:
        return {"vr": None, "z": None, "q": q}
    mu = r.mean()
    dev = r - mu
    var1 = float(np.sum(dev ** 2) / (t - 1))
    rq = p[q:] - p[:-q]
    m = q * (t - q + 1) * (1 - q / t)
    varq = float(np.sum((rq - q * mu) ** 2) / m)
    if var1 <= 0:
        return {"vr": None, "z": None, "q": q}
    vr = varq / var1
    denom = float(np.sum(dev ** 2)) ** 2
    theta = 0.0
    for j in range(1, q):
        delta = float(np.sum((dev[j:] ** 2) * (dev[:-j] ** 2))) / denom * t
        theta += (2.0 * (q - j) / q) ** 2 * delta
    z = (vr - 1.0) / math.sqrt(theta / t) if theta > 0 else None
    return {"vr": vr, "z": z, "q": q}


def _kalman_llt(y: np.ndarray, q_level: float, q_slope: float, r_obs: float):
    F = np.array([[1.0, 1.0], [0.0, 1.0]])
    H = np.array([1.0, 0.0])
    Q = np.diag([q_level, q_slope])
    x = np.array([y[0], 0.0])
    P = np.diag([r_obs * 10.0, r_obs])
    ll = 0.0
    for obs in y[1:]:
        x = F @ x
        P = F @ P @ F.T + Q
        s = float(H @ P @ H + r_obs)
        innov = float(obs - H @ x)
        k = (P @ H) / s
        x = x + k * innov
        P = P - np.outer(k, H) @ P
        ll += -0.5 * (math.log(2 * math.pi * s) + innov * innov / s)
    return x, P, ll


def kalman_trend(prices: np.ndarray, lookback: int = 200) -> Dict[str, Optional[float]]:
    """Local-linear-trend Kalman filter; noise ratios chosen by maximum likelihood on a small grid.
    Output: filtered slope (points/bar), its std, t-stat and P(slope > 0)."""
    y = np.asarray(prices, dtype=float)
    y = y[np.isfinite(y)][-lookback:]
    if len(y) < 30:
        return {"slope": None, "slope_std": None, "t": None, "prob_up": None, "level": None}
    base = float(np.var(np.diff(y))) or 1e-6
    best = None
    for lr in (0.05, 0.3, 1.0):
        for sr in (1e-4, 1e-3, 1e-2):
            for orat in (0.1, 0.5):
                x, P, ll = _kalman_llt(y, base * lr, base * sr, base * orat)
                if best is None or ll > best[2]:
                    best = (x, P, ll, (lr, sr, orat))
    x, P, _, ratios = best
    slope_std = math.sqrt(max(P[1, 1], 1e-18))
    t = float(x[1] / slope_std)
    return {"slope": float(x[1]), "slope_std": slope_std, "t": t, "prob_up": float(norm.cdf(t)), "level": float(x[0]),
            "noise_ratios": ratios}


def gaussian_hmm(returns: np.ndarray, n_states: int = 3, n_iter: int = 120, tol: float = 1e-6,
                 seeds: tuple = (0, 1)) -> Optional[dict]:
    """Gaussian HMM via scaled Baum-Welch. States sorted by mean (bear -> bull).
    Uses FILTERED (causal) state probabilities for the last day - no look-ahead."""
    x = np.asarray(returns, dtype=float)
    x = x[np.isfinite(x)]
    T = len(x)
    if T < 150:
        return None
    var_all = float(np.var(x))
    floor = max(var_all * 1e-3, 1e-12)
    best = None
    for seed in seeds:
        rng = np.random.default_rng(seed)
        qs = np.sort(np.quantile(x, np.linspace(0.15, 0.85, n_states)) + rng.normal(0, np.std(x) * 0.05, n_states))
        mu = qs.copy()
        var = np.full(n_states, var_all) * (0.6 + 0.8 * rng.random(n_states))
        A = np.full((n_states, n_states), 0.05 / max(n_states - 1, 1))
        np.fill_diagonal(A, 0.95)
        pi = np.full(n_states, 1.0 / n_states)
        prev_ll = -np.inf
        ll = -np.inf
        for _ in range(n_iter):
            B = np.exp(-0.5 * (x[:, None] - mu[None, :]) ** 2 / var[None, :]) / np.sqrt(2 * np.pi * var[None, :])
            B = np.maximum(B, 1e-300)
            alpha = np.zeros((T, n_states))
            c = np.zeros(T)
            alpha[0] = pi * B[0]
            c[0] = alpha[0].sum()
            alpha[0] /= c[0]
            for t in range(1, T):
                alpha[t] = (alpha[t - 1] @ A) * B[t]
                c[t] = alpha[t].sum()
                alpha[t] /= c[t]
            beta = np.ones((T, n_states))
            for t in range(T - 2, -1, -1):
                beta[t] = (A @ (B[t + 1] * beta[t + 1])) / c[t + 1]
            gamma = alpha * beta
            gamma /= gamma.sum(axis=1, keepdims=True)
            # sum_t xi_t = A * (alpha[:-1]^T @ (B[1:] * beta[1:] / c[1:]))  - one matrix product
            xi_sum = A * (alpha[:-1].T @ (B[1:] * beta[1:] / c[1:, None]))
            pi = gamma[0]
            A = xi_sum / np.maximum(xi_sum.sum(axis=1, keepdims=True), 1e-300)
            w = gamma.sum(axis=0)
            mu = (gamma * x[:, None]).sum(axis=0) / np.maximum(w, 1e-300)
            var = np.maximum((gamma * (x[:, None] - mu[None, :]) ** 2).sum(axis=0) / np.maximum(w, 1e-300), floor)
            ll = float(np.sum(np.log(c)))
            if abs(ll - prev_ll) < tol * max(1.0, abs(ll)):
                break
            prev_ll = ll
        if best is None or ll > best["ll"]:
            best = {"ll": ll, "mu": mu.copy(), "var": var.copy(), "A": A.copy(), "filtered": alpha[-1].copy(), "gamma_mean": gamma.mean(axis=0)}
    order = np.argsort(best["mu"])
    mu, var = best["mu"][order], best["var"][order]
    A = best["A"][np.ix_(order, order)]
    filt = best["filtered"][order]
    nxt = filt @ A
    sd = np.sqrt(var)
    labels = ["Bear", "Neutral", "Bull"] if n_states == 3 else ["State %d" % (i + 1) for i in range(n_states)]
    p_up = float(np.sum(nxt * (1.0 - norm.cdf(-mu / sd))))
    exp_ret = float(np.sum(nxt * mu))
    exp_var = float(np.sum(nxt * (var + mu ** 2)) - exp_ret ** 2)
    states: List[dict] = []
    for i in range(n_states):
        states.append({"label": labels[i], "mean": float(mu[i]), "vol": float(sd[i]), "prob_now": float(filt[i]),
                       "prob_next": float(nxt[i]), "persistence": float(A[i, i]),
                       "expected_duration": float(1.0 / max(1e-9, 1.0 - A[i, i]))})
    current = int(np.argmax(filt))
    return {"states": states, "current": labels[current], "p_up_next": p_up, "expected_return": exp_ret,
            "expected_vol": math.sqrt(max(exp_var, 0.0)), "loglik": best["ll"], "n": int(T),
            "transition": A.tolist()}
