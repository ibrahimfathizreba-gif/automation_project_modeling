"""FastAPI surface for the AI Labor Market Simulation."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Optional

from fastapi import Body, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from backend.simulation import (
    compare_scenarios,
    export_csv,
    get_country_baseline,
    monte_carlo,
    run_scenario,
    sensitivity,
    validate,
)
from backend.abm import run_abm_scenario, compare_abm_scenarios
from backend.forecast import forecast_unemployment
from backend.llm import (analyze_with_local_llm, list_available_models,
                         generate_builtin_summary, analyze_with_groq,
                         list_groq_models)

DATA_DIR = Path(__file__).parent / "data"


app = FastAPI(
    title="AI Labor Market Impact Simulation API",
    description="20-year labor-market simulation under AI adoption scenarios.",
    version="2.0.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Curated 10-category grouping inspired by Frey & Osborne 2013 (Oxford Martin
# School). Kept here as the single source of truth — the frontend fetches it
# from this endpoint instead of hardcoding the values.
OXFORD_RISK_DATA = {
    "jobs": [
        "Clerical", "Transport", "Manufacturing", "Retail", "Food Service",
        "Healthcare Support", "Education", "Management", "Engineering", "Creative",
    ],
    "risk": [0.96, 0.89, 0.85, 0.77, 0.72, 0.35, 0.22, 0.18, 0.12, 0.08],
    "source": "Frey & Osborne 2013 (Oxford Martin School) — 10-category simplification",
}


class AnalyzeRequest(BaseModel):
    scenario:       Optional[str]   = "moderate"
    horizon:        Optional[int]   = 20
    adoption_speed: Optional[float] = 1.0
    country:        Optional[str]   = "WLD"
    model:          Optional[str]   = None
    # engine: "builtin" (default, deterministic, always works) or "ollama" (requires Ollama)
    engine:         Optional[str]   = "builtin"


# 30 most-relevant World Bank country codes for the frontend dropdown.
COUNTRIES = [
    {"code": "WLD", "name": "World"},
    {"code": "USA", "name": "United States"},
    {"code": "CHN", "name": "China"},
    {"code": "IND", "name": "India"},
    {"code": "JPN", "name": "Japan"},
    {"code": "DEU", "name": "Germany"},
    {"code": "GBR", "name": "United Kingdom"},
    {"code": "FRA", "name": "France"},
    {"code": "BRA", "name": "Brazil"},
    {"code": "ITA", "name": "Italy"},
    {"code": "CAN", "name": "Canada"},
    {"code": "KOR", "name": "South Korea"},
    {"code": "AUS", "name": "Australia"},
    {"code": "ESP", "name": "Spain"},
    {"code": "MEX", "name": "Mexico"},
    {"code": "IDN", "name": "Indonesia"},
    {"code": "NLD", "name": "Netherlands"},
    {"code": "SAU", "name": "Saudi Arabia"},
    {"code": "TUR", "name": "Türkiye"},
    {"code": "CHE", "name": "Switzerland"},
    {"code": "POL", "name": "Poland"},
    {"code": "SWE", "name": "Sweden"},
    {"code": "BEL", "name": "Belgium"},
    {"code": "ARE", "name": "United Arab Emirates"},
    {"code": "ARG", "name": "Argentina"},
    {"code": "ZAF", "name": "South Africa"},
    {"code": "EGY", "name": "Egypt"},
    {"code": "ISR", "name": "Israel"},
    {"code": "SGP", "name": "Singapore"},
    {"code": "NOR", "name": "Norway"},
]


# ─────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────

@app.get("/")
def root():
    return {"message": "AI Labor Market Simulation API", "version": app.version}


@app.get("/api/simulate/{scenario}")
def simulate(scenario: str, horizon: int = 20,
             adoption_speed: float = 1.0, country: str = "WLD", export: bool = False,
             automation_rate: Optional[float] = None):
    """Run the 20-year simulation.

    Args:
        scenario:         slow | moderate | rapid (sets base automation rate)
        horizon:          years to project
        adoption_speed:   multiplier on S-curve steepness (slider)
        country:          WB country code
        export:           if true, also write a CSV file
        automation_rate:  if given (0..0.20), OVERRIDES the scenario's rate.
                          E.g., the sidebar "Automation Rate" slider sets this
                          as a percent (5 → 0.05).
    """
    if scenario not in {"slow", "moderate", "rapid"}:
        raise HTTPException(400, f"Invalid scenario '{scenario}'. Use slow|moderate|rapid.")
    try:
        # Sliders pass a 1-12 percent value; convert to fraction.
        # NOTE: use >= 1.0 so slider's minimum (1%) is correctly divided.
        # The previous strict > 1.0 left value=1 as literally 1.0 (100% automation),
        # which destroyed every job each year and produced bogus ~95% unemployment.
        if automation_rate is not None and automation_rate >= 1.0:
            automation_rate = automation_rate / 100.0
        results = run_scenario(scenario, horizon=horizon,
                               adoption_speed=adoption_speed, country=country,
                               override_rate=automation_rate)
        try:
            # Match the simulation year range exactly (2026 .. 2026+horizon-1)
            # so the ML forecast line overlays the math model line cleanly.
            results["ml_forecast"] = forecast_unemployment(2026, 2026 + horizon - 1)
        except Exception:
            results["ml_forecast"] = None
        if export:
            results["csv_path"] = export_csv(results, f"simulation_{scenario}_{country}.csv")
        return results
    except Exception as e:
        raise HTTPException(500, f"Simulation error: {e}")


@app.get("/api/compare")
def compare(horizon: int = 20, adoption_speed: float = 1.0, country: str = "WLD"):
    try:
        return compare_scenarios(horizon=horizon, adoption_speed=adoption_speed, country=country)
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/api/baseline")
def baseline(country: str = "WLD"):
    """Show the live-data baseline (employment, workforce, GDP, sector splits) for a country."""
    try:
        return get_country_baseline(country)
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/api/countries")
def countries():
    """List of supported countries for the frontend dropdown."""
    return {"countries": COUNTRIES}


@app.get("/api/monte-carlo")
def monte_carlo_endpoint(n_simulations: int = 1000, horizon: int = 20):
    n_simulations = min(max(n_simulations, 100), 5000)
    try:
        return monte_carlo(n_simulations=n_simulations, horizon=horizon)
    except Exception as e:
        raise HTTPException(500, f"Monte Carlo error: {e}")


@app.get("/api/sensitivity")
def sensitivity_endpoint(scenario: str = "moderate", country: str = "WLD"):
    try:
        return sensitivity(scenario, country=country)
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/api/validate")
def validate_endpoint(start: int = 2000, end: int = 2020,
                       adoption_speed: float = 1.0,
                       automation_rate: Optional[float] = None):
    """Backtest the model against World Bank data over a configurable range.

    Args:
      start, end        — year range for the backtest (defaults 2000–2020)
      adoption_speed    — multiplies historical AI rollout speed; lets users
                          see how their slider value affects the predicted line
      automation_rate   — overrides displacement rate (5..12 percent OR fraction)
    """
    if end <= start:
        raise HTTPException(400, "end must be after start")
    try:
        return validate(start, end,
                        adoption_speed=adoption_speed,
                        automation_rate=automation_rate)
    except Exception as e:
        raise HTTPException(500, f"Validation error: {e}")


@app.post("/api/analyze")
def analyze(body: AnalyzeRequest = Body(...)):
    """Generate an Arabic economic advisory report from the simulation results.

    Three engines available:
      - "builtin" (default): deterministic Python report generator. No external
        service needed. Always works. Recommended for demos and presentations.
      - "groq":     real cloud LLM via Groq (free API, llama-3.3-70b).
                    Gives variable, contextual output each time.
                    Requires GROQ_API_KEY env var.
      - "ollama":   uses the locally-installed Ollama LLM.
                    Requires Ollama running on localhost:11434.

    Any LLM failure falls back to the built-in so the user never sees an empty
    response.
    """
    try:
        results = run_scenario(body.scenario, horizon=body.horizon,
                               adoption_speed=body.adoption_speed,
                               country=body.country or "WLD")
        engine = (body.engine or "builtin").lower()

        if engine == "groq":
            try:
                resp = analyze_with_groq(results, model=body.model)
                if resp.get("success"):
                    return resp
                # Key missing or API error → keep the error message so user knows
                return resp
            except Exception as e:
                fallback = generate_builtin_summary(results)
                fallback["model"] = fallback["model"] + f" (Groq error — fallback: {e})"
                return fallback

        if engine == "ollama":
            try:
                resp = analyze_with_local_llm(results, model=body.model)
                if resp.get("success"):
                    return resp
            except Exception:
                pass
            fallback = generate_builtin_summary(results)
            fallback["model"] = fallback["model"] + " (Ollama unavailable — fallback)"
            return fallback

        # Default: built-in
        return generate_builtin_summary(results)
    except Exception as e:
        raise HTTPException(500, f"Analysis error: {e}")


@app.get("/api/groq-models")
def groq_models():
    """List Groq models (if GROQ_API_KEY is set)."""
    return list_groq_models()


@app.get("/api/models")
def models():
    return list_available_models()


@app.get("/api/oxford-risk")
def oxford_risk():
    """Static automation-risk reference table for the AI Impact chart."""
    return OXFORD_RISK_DATA


# Per-sector automation risk (used by the Sector Analysis page risk table).
# Source: Frey & Osborne 2013 — aggregated risk percentages by sector.
SECTOR_RISK_DATA = {
    "Tech":          0.12,
    "Manufacturing": 0.85,
    "Healthcare":    0.35,
    "Services":      0.77,
}

@app.get("/api/sector-risk")
def sector_risk():
    """Per-sector automation risk percentages. Single source of truth so the
    frontend doesn't duplicate constants. Used by sector.html's risk table."""
    return {
        "risk":   SECTOR_RISK_DATA,
        "source": "Frey & Osborne 2013, Oxford Martin School — sector aggregation",
    }


@app.get("/api/abm/simulate/{scenario}")
def abm_simulate(scenario: str, horizon: int = 20, n_agents: int = 5000,
                 n_firms_per_sector: int = 30, adoption_speed: float = 1.0,
                 country: str = "WLD", seed: int = 42,
                 automation_rate: Optional[float] = None):
    """Run the agent-based simulation (Step 1.1 skeleton).

    Returns the same dict shape as /api/simulate/{scenario}, plus
    `model='abm'` and `runtime_sec`. Adds `top1_income_share` for inequality.
    """
    if scenario not in {"slow", "moderate", "rapid"}:
        raise HTTPException(400, f"Invalid scenario '{scenario}'. Use slow|moderate|rapid.")
    try:
        return run_abm_scenario(
            scenario=scenario, horizon=horizon, n_agents=n_agents,
            n_firms_per_sector=n_firms_per_sector,
            adoption_speed=adoption_speed, country=country, seed=seed,
            automation_rate=automation_rate,
        )
    except Exception as e:
        raise HTTPException(500, f"ABM simulation error: {e}")


@app.get("/api/abm/compare")
def abm_compare(horizon: int = 20, n_agents: int = 5000,
                n_firms_per_sector: int = 30, adoption_speed: float = 1.0,
                country: str = "WLD", seed: int = 42):
    """Run all three scenarios on the ABM in one call."""
    try:
        return compare_abm_scenarios(
            horizon=horizon, n_agents=n_agents,
            n_firms_per_sector=n_firms_per_sector,
            adoption_speed=adoption_speed, country=country, seed=seed,
        )
    except Exception as e:
        raise HTTPException(500, f"ABM compare error: {e}")


@app.get("/api/oxford-full")
def oxford_full():
    """Curated subset of the Frey & Osborne (2013) 702-occupation dataset.

    Returns ~50 occupations spanning the full automation-probability range.
    Source: Appendix A of Frey, C. B., & Osborne, M. A. (2013). "The Future
    of Employment." Oxford Martin School.
    """
    csv_path = DATA_DIR / "frey_osborne.csv"
    occupations = []
    with csv_path.open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            occupations.append({
                "rank":        int(row["rank"]),
                "probability": float(row["probability"]),
                "soc_code":    row["soc_code"],
                "occupation":  row["occupation"],
            })
    return {
        "occupations": occupations,
        "count":       len(occupations),
        "source":      "Frey & Osborne 2013 — Appendix A (curated subset)",
        "full_dataset_note": "Full 702-row dataset is in the original paper's Appendix A.",
    }
