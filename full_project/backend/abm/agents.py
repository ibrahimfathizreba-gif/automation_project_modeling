"""
Worker and Firm agents for the ABM labor-market simulation.

Step 1.1: skeleton — minimal attributes + a step() method.
- WorkerAgent: earns wage if employed, accumulates savings, ticks unemployed counter.
- FirmAgent: tries to maintain a target headcount given revenue/wage ratio.
- Spending feedback (1.2), retraining (1.3), and policy (1.4) build on these.

All monetary values are in **thousands of USD per agent per year**.
Each agent represents a *slice* of real workers/firms — see calibration.py.
"""
from __future__ import annotations

from typing import Optional, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from .model import LaborMarketModel


# ─────────────────────────────────────────────────────────────────────
# Skill / sector tables — mirror backend.simulation constants but live
# in agent-space (per-agent, not per-economy).
# ─────────────────────────────────────────────────────────────────────

SKILL_TIERS = ["L1_basic", "L2_semi", "L3_intermediate", "L4_advanced", "L5_expert"]
SECTORS     = ["Tech", "Manufacturing", "Healthcare", "Services"]

# (share_of_workforce, base_wage_thousands_usd, ai_risk, wage_pressure)
SKILL_PARAMS = {
    "L1_basic":        (0.20,   33.0, 0.75, -0.15),
    "L2_semi":         (0.30,   49.0, 0.55, -0.08),
    "L3_intermediate": (0.25,   73.0, 0.35,  0.02),
    "L4_advanced":     (0.15,  115.0, 0.15,  0.12),
    "L5_expert":       (0.10,  200.0, 0.05,  0.22),
}

# Per-sector: (default_share_of_jobs, automation_rate, growth_rate)
SECTOR_PARAMS = {
    "Tech":          (0.10, 0.04, 0.06),
    "Manufacturing": (0.22, 0.08, 0.01),
    "Healthcare":    (0.13, 0.02, 0.04),
    "Services":      (0.55, 0.06, 0.02),
}


# ─────────────────────────────────────────────────────────────────────
# Worker
# ─────────────────────────────────────────────────────────────────────

class WorkerAgent:
    """One worker (or a slice of workers) in the simulated labor market.

    Attributes are scalars — one worker == one simulated person. Real-world
    scale is recovered by `scaling_factor` in calibration.py.
    """

    def __init__(
        self,
        model: "LaborMarketModel",
        unique_id: int,
        skill_tier: str,
        sector: str,
        wage: float,
        productivity: float,
    ):
        self.model = model
        self.unique_id = unique_id
        self.skill_tier = skill_tier
        self.sector = sector
        self.wage = wage                       # thousands USD / year
        self.productivity = productivity       # 0.5..2.0
        self.employed: bool = True
        self.employer: Optional["FirmAgent"] = None
        self.years_unemployed: int = 0
        self.savings: float = wage * 0.5       # start with 6 months of wages in bank
        # Step 1.3 placeholder — retraining toward a higher skill tier.
        self.retraining_progress: float = 0.0
        # Track income for top-1% computation (Step 1.5 metrics).
        self.last_income: float = wage if self.employed else 0.0

    # -----------------------------------------------------------------
    def step(self) -> None:
        """Per-year update. Called by the model in worker-batch phase."""
        if self.employed and self.employer is not None:
            # Worker earns wage; spends a fraction on consumer goods.
            self.savings += self.wage
            self.last_income = self.wage
            self.model.record_spending(self, self.wage)
        else:
            self.years_unemployed += 1
            # Unemployed workers drain savings (food, rent) at a baseline rate.
            self.savings = max(0.0, self.savings - self.wage * 0.4)
            self.last_income = 0.0

        # Worker retraining probability (placeholder for Step 1.3).
        if not self.employed:
            self._maybe_retrain()

    # -----------------------------------------------------------------
    def _maybe_retrain(self) -> None:
        """Step 1.3 stub — full retraining logic wired in Step 1.3."""
        base_rate = 0.02 + 0.03 * (SKILL_TIERS.index(self.skill_tier) / (len(SKILL_TIERS) - 1))
        # Uplift from policy subsidy (Step 1.4 will read from government agent).
        subsidy = getattr(self.model, "retraining_subsidy", 0.0)
        p = min(0.5, base_rate * (1.0 + subsidy))
        if np.random.random() < p:
            self.retraining_progress = min(1.0, self.retraining_progress + 0.1)

    # -----------------------------------------------------------------
    def hire(self, firm: "FirmAgent", wage_override: Optional[float] = None) -> None:
        """Transition to employed state."""
        self.employed = True
        self.employer = firm
        self.years_unemployed = 0
        if wage_override is not None:
            self.wage = wage_override

    def fire(self) -> None:
        """Transition to unemployed state."""
        self.employed = False
        self.employer = None
        self.years_unemployed = 0

    # -----------------------------------------------------------------
    def __repr__(self) -> str:
        status = "E" if self.employed else "U"
        return f"W{self.unique_id}[{self.skill_tier[:2]}/{self.sector[:3]}/{status}]"


# ─────────────────────────────────────────────────────────────────────
# Firm
# ─────────────────────────────────────────────────────────────────────

class FirmAgent:
    """One firm (or a slice of firms) in a single sector.

    A firm holds a roster of workers and decides each year whether to
    expand or contract based on revenue vs. wage bill.
    """

    def __init__(
        self,
        model: "LaborMarketModel",
        unique_id: int,
        sector: str,
        initial_headcount: int,
        productivity: float,
    ):
        self.model = model
        self.unique_id = unique_id
        self.sector = sector
        self.headcount = initial_headcount
        self.productivity = productivity         # base productivity (sector avg)
        self.ai_adoption: float = 0.05           # start at baseline (5%)
        self.revenue: float = 0.0                # rolling — refreshed each step
        self.workers: list[WorkerAgent] = []
        # Initial hire happens in model setup (model assigns workers to firms).

    # -----------------------------------------------------------------
    def step(self) -> None:
        """Per-year update — hiring/firing based on revenue / wage bill ratio.

        Step 1.1: revenue is exogenous (sector-aggregated, set by the model).
        Step 1.2 will replace this with consumer-spending-driven revenue.
        """
        wage_bill = sum(w.wage for w in self.workers)
        productivity_factor = 1.0 + self.ai_adoption ** 0.7 * 0.85
        # Firm revenue ~ headcount × per-worker revenue × productivity.
        per_worker_rev = self.model.get_sector_revenue_per_worker(self.sector) * productivity_factor
        self.revenue = self.headcount * per_worker_rev

        # ── AI-driven baseline displacement (scenario automation rate).
        # Workers displaced here go to the unemployed pool. Job *creation* is a
        # separate process — only firms with strong margins expand headcount,
        # and only ~60% of those openings get filled (skill/sector mismatch).
        # This is what produces net unemployment from automation.
        ai_displacement_rate = self.model.auto_rate * (self.ai_adoption ** 0.7) * 0.5
        ai_target_loss = int(self.headcount * ai_displacement_rate)

        # Margin-based adjustments: distress shrinks, growth expands.
        margin = (self.revenue - wage_bill) / max(wage_bill, 1e-9)
        margin_loss = 0
        margin_gain = 0
        if margin < -0.15:
            margin_loss = max(1, int(self.headcount * 0.03))
        elif margin > 0.25 and self.ai_adoption < 0.95:
            # Only true growth firms post openings — and only for sector expansion.
            margin_gain = max(1, int(self.headcount * 0.02))

        total_loss = ai_target_loss + margin_loss
        # Apply losses immediately.
        if total_loss > 0:
            self._fire_workers(total_loss)
        # Post growth openings (filled in next match phase, with 60% fill rate).
        if margin_gain > 0:
            self.model.request_hires(self, margin_gain)

        # AI adoption rises with scenario speed (S-curve) capped by sector automation rate.
        self._grow_ai_adoption()

    # -----------------------------------------------------------------
    def _fire_workers(self, n: int) -> None:
        """Fire the N least-productive workers in this firm."""
        if n <= 0 or not self.workers:
            return
        sorted_workers = sorted(self.workers, key=lambda w: w.productivity)
        for w in sorted_workers[:n]:
            w.fire()
            if w in self.workers:
                self.workers.remove(w)
        self.headcount = len(self.workers)

    def hire_worker(self, worker: WorkerAgent, wage: float) -> None:
        worker.hire(self, wage_override=wage)
        self.workers.append(worker)
        self.headcount = len(self.workers)

    # -----------------------------------------------------------------
    def _grow_ai_adoption(self) -> None:
        """Per-sector AI adoption growth (logistic + scenario speed).

        Step 1.1 baseline: a slow, steady rise driven by sector automation rate
        and scenario speed. Step 1.4 will modulate this with robot tax.
        """
        sector_auto = SECTOR_PARAMS[self.sector][1]
        speed = self.model.scenario_speed
        cap   = self.model.scenario_cap
        # Smooth logistic rise: rate depends on how far from cap we are.
        distance_to_cap = max(0.0, cap - self.ai_adoption)
        step_size = sector_auto * speed * 0.04 * distance_to_cap / max(0.05, cap)
        self.ai_adoption = min(cap, self.ai_adoption + step_size)

    # -----------------------------------------------------------------
    def __repr__(self) -> str:
        return f"F{self.unique_id}[{self.sector[:3]}/hc={self.headcount}/ai={self.ai_adoption:.2f}]"
