"""
Agent-based simulation engine for AI labor-market impact.

This package sits ALONGSIDE backend.simulation (the aggregate equation model).
The equation model is kept as the baseline; this ABM produces emergent behavior
that the equation model cannot (death spirals, sector transitions, inequality
divergence, policy damping).

Public API:
    run_abm_scenario(scenario, horizon, n_agents, country, adoption_speed)
    compare_abm_scenarios(horizon, n_agents, country, adoption_speed)
    abm_agent_stats(...)
    abm_validate(start, end, ...)
    compare_models(scenario, horizon, country, n_agents)

Step 1.1 — skeleton (no policy layer yet). Steps 1.2-1.5 will add:
  - consumer-spending feedback loop (1.2)
  - sector transitions / retraining (1.3)
  - government agent + policy layer (1.4)
  - validation + side-by-side comparison (1.5)
"""
from .abm_runner import (
    run_abm_scenario,
    compare_abm_scenarios,
)
from .agents import WorkerAgent, FirmAgent
from .model import LaborMarketModel

__all__ = [
    "run_abm_scenario",
    "compare_abm_scenarios",
    "WorkerAgent",
    "FirmAgent",
    "LaborMarketModel",
]
