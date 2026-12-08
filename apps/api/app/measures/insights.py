"""Temperature × precipitation insights for the A | B view.

When one panel holds temperature and the other precipitation (either order), the combined measures
run with temperature from the temperature panel's place and rain from the precipitation panel's
place, over the months and years both panels share. Each insight is *shown* only when it applies
(enough data, same area for the map), has enough years to test, is significant and points the way
the question asks; the rest are returned as "also checked" with the reason, never silently dropped.
"""
from dataclasses import dataclass
from typing import Callable

COMBINED = ("heat_rain_corr", "hot_dry_months", "hot_dry_days", "heat_rain_map")


@dataclass(frozen=True)
class Gate:
    applies: Callable[[dict], bool]          # e.g. the map needs one shared area
    passes: Callable[[dict], bool]           # direction / size beyond plain significance
    headline: Callable[[dict], str]
    not_applicable: str = ""


def _same_area(ctx: dict) -> bool:
    return ctx["same_place"] and ctx["temperature_place"]["type"] != "point"


GATES = {
    "heat_rain_corr": Gate(
        lambda ctx: True,
        lambda r: r.get("significant") is True and abs(r.get("rho") or 0) >= 0.1,
        lambda r: (f"{'Drier' if r['rho'] < 0 else 'Wetter'} months run hotter here "
                   f"(ρ = {r['rho']:.2f}, {r['strength']} link)."),
    ),
    "hot_dry_months": Gate(
        lambda ctx: True,
        lambda r: r.get("significant") is True and (r.get("likelihood_factor") or 0) > 1,
        lambda r: (f"Hot and dry months happen {r['likelihood_factor']:.1f}× as often as if heat and drought were "
                   f"independent ({r['compound_pct']}% of months vs {r['expected_if_independent_pct']}%)."),
    ),
    "hot_dry_days": Gate(
        lambda ctx: True,
        lambda r: r.get("significant") is True and (r.get("risk_ratio") or 0) > 1,
        lambda r: (f"Hot days are {r['risk_ratio']:.1f}× more likely inside dry stretches of {r['dry_stretch_days']}+ "
                   f"days; those days run {r['tmax_anomaly_dry_minus_other_c']:+.1f} °C warmer."),
    ),
    "heat_rain_map": Gate(
        _same_area,
        lambda r: r.get("cells_significant_fdr", 0) > 0,
        lambda r: (f"{r['cells_significant_fdr']} of {r['n_cells']} cells show a significant heat–rain link after "
                   f"false-discovery control; {r['cells_warmer_and_drier']} "
                   f"{'was' if r['cells_warmer_and_drier'] == 1 else 'were'} warmer and drier than normal in "
                   f"{r['period'][0]}{'' if r['period'][0] == r['period'][1] else '–' + str(r['period'][1])}."),
        not_applicable="The map comparison needs both panels on the same area (region, rectangle or polygon).",
    ),
}


def shared_window(a: dict, b: dict) -> dict:
    """Months both panels use (A's order), the season if both use the same one, and overlapping years."""
    months = [m for m in a["months"] if m in set(b["months"])]
    if not months:
        raise ValueError("Panels A and B share no months; pick overlapping months to relate them.")
    season = a["season"] if a["season"] and a["season"] == b["season"] else None
    period = None
    if a["period"] or b["period"]:
        spans = [p for p in (a["period"], b["period"]) if p]
        period = (max(s[0] for s in spans), min(s[1] for s in spans))
        if period[0] > period[1]:
            raise ValueError("Panels A and B share no years; pick overlapping years to relate them.")
    return {"months": months, "season": season, "period": period}


def aligned_to_a(a: dict, b: dict) -> tuple[dict, dict, list[dict]]:
    """Joint analysis on Panel A's place, months and years for both variables; B's own settings stay in B.
    Returns (a, b-as-aligned, adjustments listing what was taken from A instead of B)."""
    adjustments = []
    if b["place"] != a["place"]:
        adjustments.append({"field": "place", "from": b["place"], "to": a["place"]})
    if sorted(b["months"]) != sorted(a["months"]) or b["season"] != a["season"]:
        adjustments.append({"field": "months", "from": b["months"], "to": a["months"]})
    if b["period"] != a["period"]:
        adjustments.append({"field": "years", "from": b["period"], "to": a["period"]})
    return a, {**b, "place": a["place"], "months": a["months"], "season": a["season"], "period": a["period"]}, adjustments


def verdict(measure_id: str, result: dict | None, ctx: dict, error: str | None) -> dict:
    gate = GATES[measure_id]
    if not gate.applies(ctx):
        return {"relevant": False, "shown": False, "reason": gate.not_applicable}
    if error:
        return {"relevant": False, "shown": False, "reason": error}
    if result["confidence"] in ("low", "unavailable"):
        return {"relevant": True, "shown": False,
                "reason": f"Only {result['n_years']} complete years: descriptive, not tested."}
    if not gate.passes(result):
        return {"relevant": True, "shown": False, "reason": "Checked: no significant link in this window."}
    return {"relevant": True, "shown": True, "reason": gate.headline(result)}
