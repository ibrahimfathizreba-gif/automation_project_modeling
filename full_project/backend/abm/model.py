"""
LaborMarketModel — Mesa-based agent-based simulation of the AI labor market.

Step 1.1: skeleton. Year-by-year loop with hiring/firing + scenario control.

Per-year flow:
  1. firms.step()  — each firm decides hire/fire and grows AI adoption
  2. workers.step() — each worker earns/spends (or drains savings) and may retrain
  3. model._match_openings() — match unemployed workers to firm job openings
  4. model._collect_metrics() — record macro state for the dashboard

Step 1.2 will close the loop so firm revenue is *driven by* worker spending
instead of an exogenous sector_revenue_per_worker() lookup.
"""
from __future__ import annotations

from typing import Dict, List, Optional, TYPE_CHECKING

import numpy as np
from mesa import Model

from .agents import (
    SKILL_TIERS, SECTORS,
    SKILL_PARAMS, SECTOR_PARAMS,
    WorkerAgent, FirmAgent,
)
from .metrics import (
    gini_coefficient, unemployment_rate, gdp_trillion, ai_adoption_pct,
    mean_wage_by_skill, worker_counts_by_skill, jobs_by_sector,
    total_jobs, top1_income_share,
)

if TYPE_CHECKING:
    pass


SCENARIO_RATES = {"slow": 0.03, "moderate": 0.05, "rapid": 0.08}
SCENARIO_SPEED = {"slow": 0.60, "moderate": 1.00, "rapid": 1.50}
SCENARIO_CAP   = {"slow": 0.65, "moderate": 0.92, "rapid": 0.99}

# Fallback baseline if World Bank API is unavailable.
DEFAULT_BASELINE = {
    "labor_force":  3_600_000_000.0,
    "employment":   3_400_000_000.0,
    "gdp_trillion": 105.0,
    "sectors":      {sec: SECTOR_PARAMS[sec][0] for sec in SECTORS},
}


class LaborMarketModel(Model):
    """Agent-based labor market.

    Args:
        n_agents:           number of WorkerAgents (default 5000 — fast enough for demos)
        n_firms_per_sector: how many FirmAgents per sector (default 30)
        scenario:           "slow" | "moderate" | "rapid"
        country:            World Bank country code (or "WLD")
        adoption_speed:     multiplier on scenario's base speed
        automation_rate:    override the scenario's annual automation rate (0..1)
        country_baseline:   optional dict from backend.simulation.get_country_baseline
        rng_seed:           RNG seed for reproducibility (passed to np.random.default_rng)
    """

    def __init__(
        self,
        n_agents: int = 5000,
        n_firms_per_sector: int = 30,
        scenario: str = "moderate",
        country: str = "WLD",
        adoption_speed: float = 1.0,
        automation_rate: Optional[float] = None,
        country_baseline: Optional[Dict] = None,
        rng_seed: Optional[int] = 42,
    ):
        # Mesa 3.x uses Model.scenario for scenario discovery — pass it as our
        # own dict-shaped marker instead of clobbering that attribute.
        super().__init__(rng=np.random.default_rng(rng_seed))

        self.scenario_name = scenario
        self.country = country
        self.adoption_speed = adoption_speed
        self.scenario_speed = SCENARIO_SPEED.get(scenario, 1.0) * adoption_speed
        self.scenario_cap = SCENARIO_CAP.get(scenario, 1.0)
        self.auto_rate = (automation_rate if automation_rate is not None
                          else SCENARIO_RATES.get(scenario, 0.05))
        self.baseline = country_baseline or dict(DEFAULT_BASELINE)
        # Scaling: 1 agent ≈ N real workers. Used by metrics to recover macro totals.
        self.scaling_factor = float(self.baseline["labor_force"]) / max(1, n_agents)

        # Policy placeholders — Step 1.4 will populate via government agent.
        self.retraining_subsidy: float = 0.0
        self.ubi_amount: float = 0.0
        self.robot_tax: float = 0.0

        # Build firms and workers.
        self._build_firms(n_firms_per_sector)
        self._build_workers(n_agents)
        self._assign_workers_to_firms()

        # Pending job openings (filled in next match phase).
        self._pending_hires: List[tuple] = []   # list of (firm, n_openings)
        # Per-step spending ledger (Step 1.2 will use this).
        self._spending_by_sector: Dict[str, float] = {sec: 0.0 for sec in SECTORS}

        # ── Time-series logs — populated per step, read at the end.
        self.year_index: int = 0
        self.history: Dict[str, List] = {
            "unemployment":      [],
            "gdp":               [],
            "total_jobs":        [],
            "ai_adoption":       [],
            "gini":              [],
            "productivity":      [],
            "consumer_spending": [],
            "top1_income_share": [],
            "skills":            {tier: [] for tier in SKILL_TIERS},
            "wages":             {tier: [] for tier in SKILL_TIERS},
            "sectors":           {sec:  [] for sec  in SECTORS},
        }

    # ─────────────────────────────────────────────────────────────────
    # Initialization helpers
    # ─────────────────────────────────────────────────────────────────

    def _build_firms(self, n_firms_per_sector: int) -> None:
        self.firms: List[FirmAgent] = []
        for sector in SECTORS:
            for k in range(n_firms_per_sector):
                productivity = np.random.uniform(0.9, 1.2)
                f = FirmAgent(
                    model=self,
                    unique_id=len(self.firms),
                    sector=sector,
                    initial_headcount=0,  # assigned below
                    productivity=productivity,
                )
                self.firms.append(f)
                self.agents.add(f)

    def _build_workers(self, n_agents: int) -> None:
        self.workers: List[WorkerAgent] = []
        for i in range(n_agents):
            # Sample skill tier weighted by SKILL_PARAMS shares.
            shares = [SKILL_PARAMS[t][0] for t in SKILL_TIERS]
            skill = np.random.choice(SKILL_TIERS, p=np.array(shares) / sum(shares))
            # Sample sector weighted by SECTOR_PARAMS shares.
            sec_shares = [SECTOR_PARAMS[s][0] for s in SECTORS]
            sector = np.random.choice(SECTORS, p=np.array(sec_shares) / sum(sec_shares))
            # Wage = base × (1 + small noise). Productivity ~ 1.0 ± 0.3.
            base_wage = SKILL_PARAMS[skill][1] + np.random.uniform(-5, 5)
            productivity = float(np.clip(np.random.normal(1.0, 0.3), 0.4, 2.0))
            w = WorkerAgent(
                model=self,
                unique_id=i,
                skill_tier=skill,
                sector=sector,
                wage=base_wage,
                productivity=productivity,
            )
            self.workers.append(w)
            self.agents.add(w)

    def _assign_workers_to_firms(self) -> None:
        """Initial assignment: distribute each worker to a firm in their sector."""
        by_sector: Dict[str, List[FirmAgent]] = {s: [] for s in SECTORS}
        for f in self.firms:
            by_sector[f.sector].append(f)
        for w in self.workers:
            candidates = by_sector[w.sector]
            if not candidates:
                continue
            firm = candidates[np.random.randint(len(candidates))]
            firm.hire_worker(w, wage=w.wage)

    # ─────────────────────────────────────────────────────────────────
    # Per-year interface — called by the model runner
    # ─────────────────────────────────────────────────────────────────

    def step_one_year(self) -> None:
        """Run one year of the simulation. Called by abm_runner."""
        # Reset per-step ledgers.
        self._spending_by_sector = {sec: 0.0 for sec in SECTORS}
        self._pending_hires = []

        # Refresh revenue cache based on current employment (Step 1.1 demand coupling).
        self._refresh_revenue_cache()

        # 1. Firms decide hiring/firing and grow AI adoption.
        for f in list(self.firms):
            f.step()

        # 2. Match unemployed workers to firm openings.
        self._match_openings()

        # 3. Workers earn/spend and (maybe) retrain.
        for w in list(self.workers):
            w.step()

        # 4. Collect metrics for the dashboard.
        self._collect_metrics()
        self.year_index += 1

    def _refresh_revenue_cache(self) -> None:
        """Recompute per-worker revenue from current sector employment shares.

        Step 1.1: per-sector productivity weights × total income × sector share.
        Step 1.2 will replace this with the per-worker spending ledger (firms
        literally receive the dollars their sector's workers spent).
        """
        sector_w = {"Tech": 1.4, "Manufacturing": 1.0, "Healthcare": 1.1, "Services": 0.85}
        # Total income this year (worker wages × scaling).
        total_income_kusd = sum(w.wage for w in self.workers if w.employed) * self.scaling_factor
        # Sector employment shares.
        sec_jobs: Dict[str, int] = {s: 0 for s in SECTORS}
        for f in self.firms:
            sec_jobs[f.sector] += f.headcount
        total_jobs_ = max(1, sum(sec_jobs.values()))

        self._sector_revenue_cache = {}
        for sec in SECTORS:
            share = sec_jobs[sec] / total_jobs_
            # Per-worker revenue in this sector ≈ (income × sector productivity weight × share) / workers
            # Guard against zero-headcount sectors (fall back to baseline GDP per worker × weight).
            if sec_jobs[sec] > 0:
                per_worker = (total_income_kusd * sector_w[sec] * share) / sec_jobs[sec]
            else:
                gdp_per_worker = self.baseline["gdp_trillion"] * 1e6 / max(1, self.baseline["labor_force"])
                per_worker = gdp_per_worker * sector_w[sec]
            self._sector_revenue_cache[sec] = max(8.0, per_worker)

    # ─────────────────────────────────────────────────────────────────
    # Helper: per-sector revenue per worker (Step 1.1 placeholder)
    # ─────────────────────────────────────────────────────────────────

    def sector_revenue_per_worker(self, sector: str) -> None:
        """Backward-compat shim — replaced by _refresh_revenue_cache + get_sector_revenue_per_worker."""
        self._refresh_revenue_cache()

    def get_sector_revenue_per_worker(self, sector: str) -> float:
        """Read cached per-worker revenue. Refreshed at the start of each step."""
        cache = getattr(self, "_sector_revenue_cache", None)
        if cache is None:
            self._refresh_revenue_cache()
            cache = self._sector_revenue_cache
        return cache.get(sector, 30.0)

    # ─────────────────────────────────────────────────────────────────
    # Worker spending ledger (used by Step 1.2 — stub in Step 1.1)
    # ─────────────────────────────────────────────────────────────────

    def record_spending(self, worker: "WorkerAgent", wage: float) -> None:
        """A worker spends a fraction of their wage on consumer goods in their sector.

        For Step 1.1 we just record it; Step 1.2 will feed it back into firm revenue.
        """
        spend_fraction = 0.65
        self._spending_by_sector[worker.sector] += wage * spend_fraction

    # ─────────────────────────────────────────────────────────────────
    # Hiring requests — workers assigned to firms
    # ─────────────────────────────────────────────────────────────────

    def request_hires(self, firm: FirmAgent, n_openings: int) -> None:
        """Firm posts N job openings. Filled in _match_openings."""
        self._pending_hires.append((firm, n_openings))

    def _match_openings(self) -> None:
        """Greedy match: for each opening, pick an unemployed worker in the sector.

        Only fills a fraction of openings (mirrors JOB_CREATION_RATIO = 0.6 from
        backend.simulation). The remaining openings stay open — which is the
        realistic interpretation: not every displaced worker is reabsorbed,
        even when firms are hiring, due to skill/sector mismatch and frictions.
        """
        if not self._pending_hires:
            return
        # Job-creation ratio — fraction of openings actually filled.
        # Mirrors the equation-model assumption (0.6 = 60% of displaced workers
        # land a new job within a year).
        JOB_CREATION_RATIO = 0.6
        # Pool of unemployed workers, bucketed by sector.
        unemployed = [w for w in self.workers if not w.employed]
        np.random.shuffle(unemployed)
        unemployed_by_sec: Dict[str, List[WorkerAgent]] = {s: [] for s in SECTORS}
        for w in unemployed:
            unemployed_by_sec.setdefault(w.sector, []).append(w)

        for firm, n in self._pending_hires:
            # Only fill JOB_CREATION_RATIO × n openings.
            effective_n = int(round(n * JOB_CREATION_RATIO))
            for _ in range(effective_n):
                # Prefer same-sector workers first; fall back to any sector.
                candidates = unemployed_by_sec.get(firm.sector, [])
                if not candidates:
                    # Fallback — pick any unemployed worker from any sector.
                    for sec_pool in unemployed_by_sec.values():
                        if sec_pool:
                            candidates = sec_pool
                            break
                if not candidates:
                    break
                worker = candidates.pop(0)
                firm.hire_worker(worker, wage=worker.wage)

    # ─────────────────────────────────────────────────────────────────
    # Per-step metrics
    # ─────────────────────────────────────────────────────────────────

    def _collect_metrics(self) -> None:
        h = self.history
        h["unemployment"].append(unemployment_rate(self.workers))
        h["gdp"].append(gdp_trillion(self.workers, self.firms, self.scaling_factor))
        h["total_jobs"].append(total_jobs(self.workers))
        h["ai_adoption"].append(ai_adoption_pct(self.firms))

        # Gini from all workers' last income (incl. unemployed = 0).
        incomes = [w.last_income for w in self.workers]
        h["gini"].append(round(gini_coefficient(incomes), 4))

        # Productivity mean across firms.
        h["productivity"].append(round(float(np.mean([f.ai_adoption ** 0.7 * 0.85 + 1.0 for f in self.firms])) if self.firms else 1.0, 4))

        # Consumer spending (sum of sector spending) → trillion USD.
        spend_total_thousands = sum(self._spending_by_sector.values()) * self.scaling_factor
        h["consumer_spending"].append(round(spend_total_thousands / 1e9, 3))

        # Top-1% income share (Step 1.5 metric).
        h["top1_income_share"].append(top1_income_share(self.workers))

        # Skill-tier breakdowns.
        skill_counts = worker_counts_by_skill(self.workers)
        wage_means   = mean_wage_by_skill(self.workers)
        for tier in SKILL_TIERS:
            h["skills"][tier].append(skill_counts[tier])
            h["wages"][tier].append(wage_means[tier])

        # Sector breakdown.
        sec_jobs = jobs_by_sector(self.firms)
        for sec in SECTORS:
            h["sectors"][sec].append(sec_jobs[sec])
