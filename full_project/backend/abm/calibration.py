"""
Calibration helpers — map agent counts to real-world economy size.

We don't simulate 3.4 billion workers. Instead we simulate N agents and
multiply per-agent quantities by a scaling factor to recover macro totals.

Worker agent `wage` is in *thousands of USD per year* — so per-agent income
is reasonable to handle directly without overflow.
"""
from __future__ import annotations

from typing import Dict


def compute_scaling_factor(country_baseline: Dict, n_agents: int) -> float:
    """Real workers per simulated worker.

    Args:
        country_baseline: dict from backend.simulation.get_country_baseline
        n_agents: number of WorkerAgent instances
    """
    real_workers = float(country_baseline.get("labor_force") or 3_600_000_000)
    return real_workers / max(1, n_agents)


def aggregate_to_real(value_per_agent: float, scaling_factor: float) -> float:
    """Convert a per-agent quantity back to a real-world quantity."""
    return value_per_agent * scaling_factor
