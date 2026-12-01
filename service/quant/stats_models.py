"""Small, dependency-free statistical models with honest walk-forward (out-of-sample) evaluation:
ridge regression, L2 logistic regression (IRLS), and classification / regression metrics."""
import math
from typing import Dict, Optional, Sequence

import numpy as np
from scipy.stats import binomtest, norm


def _standardize(X: np.ndarray):
    mu = X.mean(axis=0)
    sd = X.std(axis=0)
    sd = np.where(sd > 1e-12, sd, 1.0)
    return mu, sd


def ridge_fit(X: np.ndarray, y: np.ndarray, lam: float = 1.0) -> dict:
    mu, sd = _standardize(X)
    Z = (X - mu) / sd
    ym = float(y.mean())
    p = Z.shape[1]
    coef = np.linalg.solve(Z.T @ Z + lam * np.eye(p), Z.T @ (y - ym))
    resid = y - (ym + Z @ coef)
    return {"coef": coef, "intercept": ym, "mu": mu, "sd": sd, "lam": lam,
            "resid_sd": float(np.std(resid, ddof=min(p + 1, len(y) - 1)))}


def ridge_predict(model: dict, X: np.ndarray) -> np.ndarray:
    return model["intercept"] + ((X - model["mu"]) / model["sd"]) @ model["coef"]


def select_ridge_lambda(X: np.ndarray, y: np.ndarray, lams: Sequence[float] = (0.3, 1, 3, 10, 30, 100), val_frac: float = 0.2) -> float:
    n = len(y)
    cut = int(n * (1 - val_frac))
    if cut < 30 or n - cut < 10:
        return 10.0
    best, best_lam = None, 10.0
    for lam in lams:
        m = ridge_fit(X[:cut], y[:cut], lam)
        mse = float(np.mean((ridge_predict(m, X[cut:]) - y[cut:]) ** 2))
        if best is None or mse < best:
            best, best_lam = mse, lam
    return best_lam


def walk_forward_ridge(X: np.ndarray, y: np.ndarray, min_train: int = 250, refit_every: int = 21, max_train: int = 1000) -> dict:
    n = len(y)
    pred = np.full(n, np.nan)
    sigma = np.full(n, np.nan)
    model = None
    if n <= min_train + 5:
        model = ridge_fit(X, y, 10.0) if n > X.shape[1] + 5 else None
        return {"pred": pred, "sigma": sigma, "model": model, "oos_start": None}
    for start in range(min_train, n, refit_every):
        lo = max(0, start - max_train)
        lam = select_ridge_lambda(X[lo:start], y[lo:start])
        model = ridge_fit(X[lo:start], y[lo:start], lam)
        end = min(n, start + refit_every)
        pred[start:end] = ridge_predict(model, X[start:end])
        sigma[start:end] = model["resid_sd"]
    lo = max(0, n - max_train)
    final = ridge_fit(X[lo:], y[lo:], select_ridge_lambda(X[lo:], y[lo:]))
    return {"pred": pred, "sigma": sigma, "model": final, "oos_start": min_train}


def logistic_fit(X: np.ndarray, y: np.ndarray, l2: float = 1.0, max_iter: int = 60, tol: float = 1e-8) -> dict:
    mu, sd = _standardize(X)
    Z = np.column_stack([np.ones(len(X)), (X - mu) / sd])
    w = np.zeros(Z.shape[1])
    pen = np.full(Z.shape[1], l2)
    pen[0] = 0.0
    for _ in range(max_iter):
        eta = np.clip(Z @ w, -30, 30)
        p = 1.0 / (1.0 + np.exp(-eta))
        W = np.maximum(p * (1 - p), 1e-9)
        grad = Z.T @ (y - p) - pen * w
        H = (Z * W[:, None]).T @ Z + np.diag(pen)
        try:
            step = np.linalg.solve(H, grad)
        except np.linalg.LinAlgError:
            break
        w = w + step
        if float(np.max(np.abs(step))) < tol:
            break
    return {"w": w, "mu": mu, "sd": sd, "l2": l2}


def logistic_predict(model: dict, X: np.ndarray) -> np.ndarray:
    Z = np.column_stack([np.ones(len(X)), (X - model["mu"]) / model["sd"]])
    return 1.0 / (1.0 + np.exp(-np.clip(Z @ model["w"], -30, 30)))


def walk_forward_logistic(X: np.ndarray, y: np.ndarray, min_train: int = 250, refit_every: int = 21,
                          max_train: int = 1000, l2: float = 3.0) -> dict:
    n = len(y)
    prob = np.full(n, np.nan)
    if n <= min_train + 5:
        return {"prob": prob, "model": logistic_fit(X, y, l2) if n > 30 else None, "oos_start": None}
    for start in range(min_train, n, refit_every):
        lo = max(0, start - max_train)
        m = logistic_fit(X[lo:start], y[lo:start], l2)
        end = min(n, start + refit_every)
        prob[start:end] = logistic_predict(m, X[start:end])
    lo = max(0, n - max_train)
    return {"prob": prob, "model": logistic_fit(X[lo:], y[lo:], l2), "oos_start": min_train}


def auc_score(p: np.ndarray, y: np.ndarray) -> Optional[float]:
    p, y = np.asarray(p, float), np.asarray(y, float)
    pos, neg = p[y == 1], p[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return None
    ranks = np.argsort(np.argsort(np.concatenate([pos, neg]))) + 1.0
    return float((ranks[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2.0) / (len(pos) * len(neg)))


def classification_metrics(prob: np.ndarray, y: np.ndarray) -> Dict[str, Optional[float]]:
    prob, y = np.asarray(prob, float), np.asarray(y, float)
    ok = np.isfinite(prob) & np.isfinite(y)
    prob, y = prob[ok], y[ok]
    n = int(len(y))
    if n < 20:
        return {"n": n, "accuracy": None, "brier": None, "auc": None, "base_rate": None, "p_value": None, "log_loss": None}
    pred = (prob >= 0.5).astype(float)
    acc = float(np.mean(pred == y))
    k = int(np.sum(pred == y))
    pc = np.clip(prob, 1e-6, 1 - 1e-6)
    return {"n": n, "accuracy": acc, "brier": float(np.mean((prob - y) ** 2)), "auc": auc_score(prob, y),
            "base_rate": float(np.mean(y)), "p_value": float(binomtest(k, n, 0.5, alternative="greater").pvalue),
            "log_loss": float(-np.mean(y * np.log(pc) + (1 - y) * np.log(1 - pc)))}


def regression_metrics(pred: np.ndarray, y: np.ndarray, sigma: Optional[np.ndarray] = None, flat: float = 0.0) -> Dict[str, Optional[float]]:
    pred, y = np.asarray(pred, float), np.asarray(y, float)
    ok = np.isfinite(pred) & np.isfinite(y)
    if sigma is not None:
        sigma = np.asarray(sigma, float)
        ok &= np.isfinite(sigma) & (sigma > 0)
    p, t = pred[ok], y[ok]
    n = int(len(t))
    if n < 20:
        return {"n": n, "r2_oos": None, "mae": None, "rmse": None, "hit_rate": None, "corr": None, "brier": None}
    sse = float(np.sum((t - p) ** 2))
    sst = float(np.sum(t ** 2))
    moving = np.abs(t) > flat
    hit = float(np.mean(np.sign(p[moving]) == np.sign(t[moving]))) if moving.sum() >= 10 else None
    brier = None
    if sigma is not None:
        prob_up = norm.cdf(p / sigma[ok])
        brier = float(np.mean((prob_up - (t > 0).astype(float)) ** 2))
    corr = float(np.corrcoef(p, t)[0, 1]) if np.std(p) > 0 and np.std(t) > 0 else None
    return {"n": n, "r2_oos": 1.0 - sse / sst if sst > 0 else None, "mae": float(np.mean(np.abs(t - p))),
            "rmse": math.sqrt(sse / n), "hit_rate": hit, "corr": corr, "brier": brier,
            "n_moving": int(moving.sum())}
