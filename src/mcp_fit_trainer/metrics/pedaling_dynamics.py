"""Pedaling dynamics: L/R balance, torque effectiveness, pedal smoothness.

Requires a compatible power meter (e.g. Favero Assioma). Absent per-field if
the sensor didn't report it for a given activity — never an error.
"""

from __future__ import annotations

from dataclasses import dataclass
from statistics import mean
from typing import Any, Dict, List, Optional


@dataclass
class PedalingDynamics:
    left_right_balance_pct: Optional[float]
    left_torque_effectiveness_pct: Optional[float]
    right_torque_effectiveness_pct: Optional[float]
    left_pedal_smoothness_pct: Optional[float]
    right_pedal_smoothness_pct: Optional[float]

    def to_dict(self) -> Dict[str, Optional[float]]:
        return {
            "left_right_balance_pct": self.left_right_balance_pct,
            "left_torque_effectiveness_pct": self.left_torque_effectiveness_pct,
            "right_torque_effectiveness_pct": self.right_torque_effectiveness_pct,
            "left_pedal_smoothness_pct": self.left_pedal_smoothness_pct,
            "right_pedal_smoothness_pct": self.right_pedal_smoothness_pct,
        }

    def is_empty(self) -> bool:
        return all(
            v is None
            for v in (
                self.left_right_balance_pct,
                self.left_torque_effectiveness_pct,
                self.right_torque_effectiveness_pct,
                self.left_pedal_smoothness_pct,
                self.right_pedal_smoothness_pct,
            )
        )


def _avg_field(records: List[Dict[str, Any]], field_name: str) -> Optional[float]:
    values = [r[field_name] for r in records if r.get(field_name) is not None]
    return mean(values) if values else None


def compute_pedaling_dynamics(records: List[Dict[str, Any]]) -> PedalingDynamics:
    return PedalingDynamics(
        left_right_balance_pct=_avg_field(records, "left_right_balance"),
        left_torque_effectiveness_pct=_avg_field(records, "left_torque_effectiveness"),
        right_torque_effectiveness_pct=_avg_field(records, "right_torque_effectiveness"),
        left_pedal_smoothness_pct=_avg_field(records, "left_pedal_smoothness"),
        right_pedal_smoothness_pct=_avg_field(records, "right_pedal_smoothness"),
    )
