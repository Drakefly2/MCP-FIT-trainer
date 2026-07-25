"""Rider profile: W/kg ratios and archetype classification.

Design assumption (specs.md doesn't pin an exact classification rule): each
duration's W/kg is compared to a fixed reference benchmark (config.py); the
archetype with the highest ratio wins. A simplification of the Coggan
power-profile chart, not the chart itself.
"""

from __future__ import annotations

from typing import Dict, Optional

from .. import config


def compute_rider_profile(
    mmp: Dict[int, Dict],
    ftp_w: Optional[float],
    weight_kg: Optional[float],
    reference_wkg: Dict[str, float] = config.RIDER_PROFILE_REFERENCE_WKG,
) -> Dict:
    if weight_kg is None or weight_kg <= 0:
        return {"wkg": None, "classification": None, "note": "weight unknown"}

    def wkg_at(duration_s: int) -> Optional[float]:
        entry = mmp.get(duration_s)
        w = entry["watts"] if entry else None
        return w / weight_kg if w is not None else None

    wkg_5s = wkg_at(5)
    wkg_1min = wkg_at(60)
    wkg_5min = wkg_at(300)
    wkg_ftp = ftp_w / weight_kg if ftp_w else None

    ratios = {
        "sprinteur": (wkg_5s / reference_wkg["sprint_5s"]) if wkg_5s else None,
        "puncheur": (wkg_1min / reference_wkg["puncheur_1min"]) if wkg_1min else None,
        "rouleur": (wkg_5min / reference_wkg["rouleur_5min"]) if wkg_5min else None,
        "grimpeur": (wkg_ftp / reference_wkg["grimpeur_ftp"]) if wkg_ftp else None,
    }
    valid_ratios = {k: v for k, v in ratios.items() if v is not None}
    classification = max(valid_ratios, key=valid_ratios.get) if valid_ratios else None

    return {
        "wkg": {
            "5s": round(wkg_5s, 2) if wkg_5s else None,
            "1min": round(wkg_1min, 2) if wkg_1min else None,
            "5min": round(wkg_5min, 2) if wkg_5min else None,
            "ftp": round(wkg_ftp, 2) if wkg_ftp else None,
        },
        "classification": classification,
        "classification_ratios": {k: round(v, 2) for k, v in valid_ratios.items()},
    }
