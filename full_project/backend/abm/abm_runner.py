"""
Project-conventions wrapper for the ABM.

Runs the LaborMarketModel for `horizon` years and returns a dict shaped like
backend.simulation.run_scenario so the frontend can render either model with
zero changes.

Outputs (per /api/simulate/{scenario} contract):
    scenario, country, automation_rate,
    years, unemployment, gdp, total_jobs, ai_adoption, gini, productivity,
    consumer_spending, skills, wages, sectors, summary, report
"""
from __future__ import annotations

import time
from typing import Any, Dict, Optional

import numpy as np

from .agents import SECTORS, SKILL_TIERS
from .model import LaborMarketModel, SCENARIO_RATES, DEFAULT_BASELINE


def _country_baseline_or_default(country: str) -> Dict:
    """Pull the WB baseline if available, else use the DEFAULT_BASELINE fallback."""
    try:
        from backend.simulation import get_country_baseline
        base = get_country_baseline(country)
        if base and base.get("employment"):
            return base
    except Exception:
        pass
    return dict(DEFAULT_BASELINE)


def _build_results_dict(model: LaborMarketModel, scenario: str,
                        base_year: int = 2026) -> Dict[str, Any]:
    """Convert model.history into the run_scenario-shaped output dict."""
    h = model.history
    horizon = len(h["unemployment"])
    years = list(range(base_year, base_year + horizon))
    auto_rate = model.auto_rate

    # Summary stats per metric (mirror run_scenario.summarize).
    summary: Dict[str, Any] = {}
    for key in ("unemployment", "gdp", "ai_adoption", "gini", "productivity"):
        arr = np.array(h.get(key, []), dtype=float)
        if arr.size:
            summary[key] = {
                "mean": round(float(np.mean(arr)), 4),
                "std":  round(float(np.std(arr)),  4),
                "min":  round(float(np.min(arr)),  4),
                "max":  round(float(np.max(arr)),  4),
            }

    # Final-year report block.
    report: Dict[str, Any] = {
        "scenario":               scenario,
        "automation_rate":        auto_rate,
        "horizon_years":          horizon,
        "start_year":             years[0]  if years else base_year,
        "end_year":               years[-1] if years else base_year + horizon - 1,
        "final_unemployment_pct": h["unemployment"][-1] if h["unemployment"] else 0,
        "final_gdp_trillion":     h["gdp"][-1]          if h["gdp"]          else 0,
        "final_ai_adoption_pct":  h["ai_adoption"][-1]  if h["ai_adoption"]  else 0,
        "final_gini":             h["gini"][-1]         if h["gini"]         else 0,
        "peak_unemployment":      max(h["unemployment"]) if h["unemployment"] else 0,
    }

    return {
        "scenario":          scenario,
        "country":           model.country,
        "model":             "abm",       # ← distinguishes from equation-model output
        "automation_rate":   auto_rate,
        "n_agents":          len(model.workers),
        "n_firms":           len(model.firms),
        "scaling_factor":    model.scaling_factor,
        "years":             years,
        "unemployment":      list(h["unemployment"]),
        "gdp":               list(h["gdp"]),
        "total_jobs":        list(h["total_jobs"]),
        "ai_adoption":       list(h["ai_adoption"]),
        "gini":              list(h["gini"]),
        "productivity":      list(h["productivity"]),
        "consumer_spending": list(h["consumer_spending"]),
        "top1_income_share": list(h["top1_income_share"]),
        "skills":            {tier: list(vals) for tier, vals in h["skills"].items()},
        "wages":             {tier: list(vals) for tier, vals in h["wages"].items()},
        "sectors":           {sec:  list(vals) for sec,  vals in h["sectors"].items()},
        "summary":           summary,
        "report":            report,
    }


# ─────────────────────────────────────────────────────────────────────
# Public entry points
# ─────────────────────────────────────────────────────────────────────

def run_abm_scenario(
    scenario: str = "moderate",
    horizon: int = 20,
    n_agents: int = 5000,
    n_firms_per_sector: int = 30,
    adoption_speed: float = 1.0,
    automation_rate: Optional[float] = None,
    country: str = "WLD",
    seed: int = 42,
) -> Dict[str, Any]:
    """Run the ABM for `horizon` years and return a JSON-ready dict."""
    if scenario not in SCENARIO_RATES:
        scenario = "moderate"
    # Sliders pass a percent (5 → 0.05); convert if needed.
    if automation_rate is not None and automation_rate >= 1.0:
        automation_rate = automation_rate / 100.0

    baseline = _country_baseline_or_default(country)

    t0 = time.time()
    model = LaborMarketModel(
        n_agents=n_agents,
        n_firms_per_sector=n_firms_per_sector,
        scenario=scenario,
        country=country,
        adoption_speed=adoption_speed,
        automation_rate=automation_rate,
        country_baseline=baseline,
        rng_seed=seed,
    )
    for _ in range(horizon):
        model.step_one_year()
    results = _build_results_dict(model, scenario)
    results["runtime_sec"] = round(time.time() - t0, 3)
    return results


def compare_abm_scenarios(
    horizon: int = 20,
    n_agents: int = 5000,
    n_firms_per_sector: int = 30,
    adoption_speed: float = 1.0,
    country: str = "WLD",
    seed: int = 42,
) -> Dict[str, Any]:
    """Run all three scenarios in one call (mirrors /api/compare)."""
    return {
        name: run_abm_scenario(
            name, horizon=horizon, n_agents=n_agents,
            n_firms_per_sector=n_firms_per_sector,
            adoption_speed=adoption_speed, country=country, seed=seed,
        )
        for name in SCENARIO_RATES
    }