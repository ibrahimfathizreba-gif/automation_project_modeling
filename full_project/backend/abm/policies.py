"""
Policy layer — Step 1.4 will populate this with UBI, retraining subsidy,
robot tax, and a GovernmentAgent.

Step 1.1 leaves a placeholder function for retraining-subsidy lookup so
WorkerAgent._maybe_retrain can already read from the model.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .model import LaborMarketModel


def apply_policies(model: "LaborMarketModel") -> None:
    """Hook called once per step. Step 1.4 will implement the actual mechanics."""
    # Currently a no-op — UBI/robot tax haven't been wired in yet.
    return None