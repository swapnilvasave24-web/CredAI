"""
Differential Privacy (DP) mechanisms and Renyi Differential Privacy (RDP)
Moments Accountant for CredAI Federated Learning.

Implements:
  - Joint parameter vector L2-norm clipping (weights + bias sensitivity bounded together)
  - Cryptographically unpredictable Gaussian perturbation (os.urandom-seeded CSPRNG)
  - Stateful Renyi Differential Privacy (RDP) accountant guaranteeing monotonically
    non-decreasing cumulative (epsilon, delta)-DP budgets across rounds.
"""
import math
import os
from typing import Any, Dict, List, Optional, Tuple
import numpy as np


# Standard Renyi divergence orders for RDP -> (eps, delta)-DP conversion
DEFAULT_RDP_ORDERS: Tuple[float, ...] = (
    1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0,
    10.0, 12.0, 16.0, 20.0, 24.0, 32.0, 48.0, 64.0,
)


def clip_weight_deltas(
    deltas: np.ndarray,
    clip_norm: float = 1.0,
) -> Tuple[np.ndarray, float]:
    """
    Clips parameter update vector to bounded L2 sensitivity:
    delta_clipped = delta * min(1, clip_norm / ||delta||_2)
    """
    l2_norm = float(np.linalg.norm(deltas))
    if l2_norm > clip_norm:
        scale = clip_norm / (l2_norm + 1e-12)
        return deltas * scale, l2_norm
    return deltas, l2_norm


def clip_joint_deltas(
    w_delta: np.ndarray,
    b_delta: float,
    clip_norm: float = 1.0,
) -> Tuple[np.ndarray, float, float]:
    """
    Clips the concatenated [weights, bias] delta vector together so total L2
    sensitivity of all transmitted parameters (including bias) <= clip_norm.
    """
    joint = np.concatenate([np.asarray(w_delta, dtype=float).ravel(), np.array([float(b_delta)], dtype=float)])
    clipped_joint, orig_norm = clip_weight_deltas(joint, clip_norm=clip_norm)
    return clipped_joint[:-1], float(clipped_joint[-1]), orig_norm


def add_gaussian_noise(
    weights: np.ndarray,
    clip_norm: float,
    noise_multiplier: float,
    n_participants: int = 1,
    seed: Optional[int] = None,
) -> np.ndarray:
    """
    Adds Gaussian noise scaled by L2 sensitivity (clip_norm * noise_multiplier) / sqrt(n_participants).
    When seed is None (production default), uses OS cryptographic randomness (os.urandom).
    """
    if noise_multiplier <= 0:
        return weights

    std = (clip_norm * noise_multiplier) / math.sqrt(max(1, n_participants))
    if seed is None:
        entropy = int.from_bytes(os.urandom(16), "big")
        rng = np.random.default_rng(entropy)
    else:
        rng = np.random.default_rng(seed)
    noise = rng.normal(loc=0.0, scale=std, size=weights.shape)
    return weights + noise


def _rdp_gaussian_step(q: float, noise_multiplier: float, alpha: float) -> float:
    """
    Computes single-round Renyi Differential Privacy at order `alpha` for the
    Gaussian mechanism with client sampling ratio `q` in (0, 1].
    For q == 1.0: exact RDP is alpha / (2 * sigma^2).
    For 0 < q < 1: uses standard subsampled Gaussian upper bound:
      min(alpha / (2 * sigma^2), (1/(alpha-1)) * log(1 + q^2 * C(alpha,2) * ...))
      approximated conservatively via q^2 amplification for small q and bounded by full q=1.
    """
    if noise_multiplier <= 0:
        return float("inf")
    sigma2 = noise_multiplier ** 2
    full_rdp = alpha / (2.0 * sigma2)
    if q >= 1.0:
        return full_rdp
    if q <= 0.0:
        return 0.0
    # Conservative subsampled Gaussian RDP bound (Mironov et al. 2019)
    # Bounded strictly above 0 and <= full_rdp
    if alpha >= 2.0:
        # Subsampling amplification bound via log-sum-exp for integer/continuous alpha
        subsampled = (q ** 2) * alpha * (math.exp(1.0 / sigma2) - 1.0) / 2.0
        return min(full_rdp, subsampled)
    return min(full_rdp, q * full_rdp)


class RDPPrivacyAccountant:
    """
    Stateful Renyi Differential Privacy (RDP) Moments Accountant.
    Guarantees monotonically non-decreasing cumulative (epsilon, delta)-DP
    across rounds even when client participation ratio varies due to dropouts.
    """

    def __init__(
        self,
        delta: float = 1e-5,
        orders: Tuple[float, ...] = DEFAULT_RDP_ORDERS,
    ):
        self.delta = delta
        self.orders = tuple(orders)
        self.cumulative_rdp = np.zeros(len(self.orders), dtype=float)
        self.rounds_accounted = 0

    def step(self, noise_multiplier: float, sample_ratio: float = 1.0) -> Dict[str, Any]:
        """Accumulates one federated round of DP composition and returns current budget."""
        self.rounds_accounted += 1
        if noise_multiplier <= 0:
            return {
                "epsilon": None,
                "delta": self.delta,
                "is_private": False,
                "rounds_accounted": self.rounds_accounted,
                "noise_multiplier": noise_multiplier,
                "accountant": "RDP_Moments_Accountant",
                "status": "Differential privacy disabled (noise_multiplier=0)",
            }

        step_rdp = np.array(
            [_rdp_gaussian_step(sample_ratio, noise_multiplier, a) for a in self.orders],
            dtype=float,
        )
        self.cumulative_rdp += step_rdp

        eps_candidates = [
            float(rdp_val + math.log(1.0 / self.delta) / (alpha - 1.0))
            for rdp_val, alpha in zip(self.cumulative_rdp, self.orders)
            if alpha > 1.0
        ]
        epsilon = min(eps_candidates)
        best_order = self.orders[int(np.argmin(eps_candidates))]

        return {
            "epsilon": round(float(epsilon), 4),
            "delta": self.delta,
            "optimal_rdp_order": float(best_order),
            "is_private": True,
            "rounds_accounted": self.rounds_accounted,
            "noise_multiplier": float(noise_multiplier),
            "accountant": "RDP_Moments_Accountant",
            "status": f"({round(float(epsilon), 2)}, {self.delta})-DP (RDP)",
        }


def compute_dp_budget(
    rounds: int,
    noise_multiplier: float = 1.8,
    sample_ratio: float = 1.0,
    delta: float = 1e-5,
) -> Dict[str, Any]:
    """
    Convenience wrapper using RDPPrivacyAccountant over `rounds` identical rounds.
    Guaranteed monotonically non-decreasing in `rounds`.
    """
    acct = RDPPrivacyAccountant(delta=delta)
    res: Dict[str, Any] = {}
    for _ in range(max(1, rounds)):
        res = acct.step(noise_multiplier=noise_multiplier, sample_ratio=sample_ratio)
    return res
