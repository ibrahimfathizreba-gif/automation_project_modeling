"""
Macro metrics computed from agent state.

These mirror the keys produced by backend.simulation.run_scenario so the
ABM results can be plugged into the existing frontend charts:
    years, unemployment, gdp, total_jobs, ai_adoption, gini,
    productivity, consumer_spending, skills, wages, sectors, summary, report
"""
from __future__ import annotations

from typing import Dict, List

import numpy as np

from .agents import SECTORS, SKILL_TIERS, SKILL_PARAMS, SECTOR_PARAMS


def gini_coefficient(incomes: List[float]) -> float:
    """Standard Gini (0=equal, 1=max inequality). Empty -> 0."""
    if not incomes:
        return 0.0
    arr = np.sort(np.asarray(incomes, dtype=float))
    n = arr.size
    total = arr.sum()
    if total <= 0:
        return 0.0
    return float((2 * np.sum(np.arange(1, n + 1) * arr) / (n * total)) - (n + 1) / n)


def unemployment_rate(workers) -> float:
    """% of workers that are unemployed."""
    if not workers:
        return 0.0
    n_unemployed = sum(1 for w in workers if not w.employed)
    return round(100.0 * n_unemployed / len(workers), 3)


def gdp_trillion(workers, firms, scaling_factor: float) -> float:
    """Total GDP in trillions USD = sum of worker wages × scaling_factor / 1e6.

    Worker wages are stored in *thousands* of USD, so total wages in thousands
    is sum(w.wage). Multiply by scaling_factor → real-world thousands of USD.
    Divide by 1e9 to land in trillions of USD.
    """
    wage_sum_thousands = sum(w.wage for w in workers if w.employed)
    # wage_sum is in thousands USD per simulated worker. Scaling gives real thousands.
    real_wage_sum_thousands = wage_sum_thousands * scaling_factor
    # Add firm productivity surplus (~30% of wage bill as profit/value-add).
    return round((real_wage_sum_thousands * 1.3) / 1e9, 3)


def ai_adoption_pct(firms) -> float:
    """Mean AI adoption across firms, expressed as %."""
    if not firms:
        return 0.0
    return round(100.0 * float(np.mean([f.ai_adoption for f in firms])), 3)


def mean_wage_by_skill(workers) -> Dict[str, float]:
    """Mean wage per skill tier (in thousands USD/yr per agent)."""
    out: Dict[str, List[float]] = {tier: [] for tier in SKILL_TIERS}
    for w in workers:
        out[w.skill_tier].append(w.wage)
    return {tier: round(float(np.mean(vals)) if vals else 0.0, 2)
            for tier, vals in out.items()}


def worker_counts_by_skill(workers) -> Dict[str, int]:
    """Number of workers per skill tier."""
    out: Dict[str, int] = {tier: 0 for tier in SKILL_TIERS}
    for w in workers:
        out[w.skill_tier] += 1
    return out


def jobs_by_sector(firms) -> Dict[str, int]:
    """Total jobs per sector (sum of firm headcounts)."""
    out: Dict[str, int] = {sec: 0 for sec in SECTORS}
    for f in firms:
        out[f.sector] += f.headcount
    return out


def total_jobs(workers) -> int:
    return sum(1 for w in workers if w.employed)


def top1_income_share(workers) -> float:
    """Share of total income earned by top 1% (a real inequality indicator)."""
    incomes = sorted([w.last_income for w in workers], reverse=True)
    if not incomes:
        return 0.0
    k = max(1, len(incomes) // 100)
    top = sum(incomes[:k])
    total = sum(incomes) or 1.0
    return round(100.0 * top / total, 3)
