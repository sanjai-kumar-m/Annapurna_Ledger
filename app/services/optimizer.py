import math
import numpy as np
from scipy.stats import norm


def compute_expected_outcomes(
    prep_qty: int,
    p50: float,
    sigma: float,
    unit_cost: float,
    waste_disposal_cost: float,
    shortage_penalty: float,
) -> dict:
    """
    Deterministic numerical expectation over truncated Normal(p50, sigma) demand >= 0.
    Transparently reports expected sold, waste units, lost-sales units, and costs.
    """
    q = max(0, int(round(prep_qty)))
    mu = max(0.0, float(p50))
    sd = max(1.0, float(sigma))

    # Deterministic 251-point grid spanning [max(0, mu - 4*sd), mu + 4*sd]
    lo = max(0.0, mu - 4.0 * sd)
    hi = max(lo + 1.0, mu + 4.0 * sd)
    grid = np.linspace(lo, hi, 251)
    weights = norm.pdf(grid, loc=mu, scale=sd)
    weight_sum = float(np.sum(weights))
    if weight_sum <= 0:
        probs = np.zeros_like(grid)
        probs[0] = 1.0
    else:
        probs = weights / weight_sum

    sold = np.minimum(q, grid)
    waste = np.maximum(0.0, q - grid)
    shortage = np.maximum(0.0, grid - q)

    exp_sold = float(np.sum(sold * probs))
    exp_waste = float(np.sum(waste * probs))
    exp_shortage = float(np.sum(shortage * probs))
    stockout_prob = float(np.sum(probs[grid > q])) * 100.0

    overage_unit_cost = float(unit_cost) + float(waste_disposal_cost)
    underage_unit_cost = float(shortage_penalty)

    exp_waste_cost = exp_waste * overage_unit_cost
    exp_shortage_cost = exp_shortage * underage_unit_cost
    exp_total_cost = exp_waste_cost + exp_shortage_cost

    return {
        "prep_qty": q,
        "expected_sold_units": round(exp_sold, 1),
        "expected_waste_units": round(exp_waste, 1),
        "expected_lost_sales_units": round(exp_shortage, 1),
        "stockout_probability_pct": round(stockout_prob, 1),
        "waste_rate_pct": round((exp_waste / max(q, 1)) * 100.0, 1) if q > 0 else 0.0,
        "expected_waste_cost": round(exp_waste_cost, 2),
        "expected_shortage_cost": round(exp_shortage_cost, 2),
        "expected_total_cost": round(exp_total_cost, 2),
    }


def recommend_preparation_quantity(
    forecast: dict,
    unit_cost: float,
    waste_disposal_cost: float,
    shortage_penalty: float,
    perishability_hours: float = 4.0,
    max_daily_capacity: int = 400,
    demand_multiplier: float = 1.0,
) -> dict:
    """
    FR-04 & NFR-01:
    Compute Newsvendor-optimal preparation quantity bounded by manager-approved
    shelf-life & kitchen capacity rules (no automated food-safety judgments).
    """
    p50 = max(0.0, float(forecast["p50"]) * float(demand_multiplier))
    p10 = max(0.0, float(forecast["p10"]) * float(demand_multiplier))
    p90 = max(p50, float(forecast["p90"]) * float(demand_multiplier))
    sigma_from_band = (p90 - p10) / 2.563 if p90 > p10 else 0.0
    sigma = max(sigma_from_band, float(forecast.get("uncertainty_std", 4.0)) * demand_multiplier, 2.0)

    c_o = max(0.01, float(unit_cost) + float(waste_disposal_cost))
    c_u = max(0.0, float(shortage_penalty))
    critical_ratio = c_u / (c_u + c_o)
    # Guard extreme quantiles [0.05, 0.95]
    bounded_cr = float(np.clip(critical_ratio, 0.05, 0.95))
    z_score = float(norm.ppf(bounded_cr))

    raw_buffer = z_score * sigma
    # Manager-approved perishability constraint (NFR-01): damp upward safety buffer for <=3h shelf life
    perishability_note = "Standard single-service shelf-life (zero carryover)."
    if perishability_hours <= 3.0 and raw_buffer > 0:
        raw_buffer *= 0.85
        perishability_note = (
            f"High perishability ({perishability_hours}h <= 3h): positive safety buffer damped 15%."
        )

    uncapped_qty = max(0, int(round(p50 + raw_buffer)))
    recommended_qty = int(min(max_daily_capacity, uncapped_qty))
    capped = recommended_qty < uncapped_qty

    censoring_rate = float(forecast.get("recent_censored_rate", 0.0))
    censoring_note = (
        f"Recent stock-out rate {censoring_rate*100:.0f}% adjusted in demand estimate."
        if censoring_rate > 0
        else "No recent stock-out censoring."
    )

    rationale = (
        f"Newsvendor CR={critical_ratio:.2f} (Cu=₹{c_u:.1f}, Co=₹{c_o:.1f}, z={z_score:+.2f}) "
        f"around p50={p50:.1f}±{sigma:.1f}. {perishability_note} {censoring_note}"
        + (f" Capped at max capacity {max_daily_capacity}." if capped else "")
    )

    balanced_eval = compute_expected_outcomes(
        recommended_qty, p50, sigma, unit_cost, waste_disposal_cost, shortage_penalty
    )

    return {
        "recommended_qty": recommended_qty,
        "critical_ratio": round(critical_ratio, 3),
        "z_score": round(z_score, 3),
        "adjusted_p50": round(p50, 1),
        "adjusted_p10": round(max(0.0, p50 - 1.2815 * sigma), 1),
        "adjusted_p90": round(p50 + 1.2815 * sigma, 1),
        "sigma": round(sigma, 1),
        "capacity_capped": capped,
        "rationale": rationale,
        "expected_outcomes": balanced_eval,
        "declared_assumptions": {
            "unit_cost": round(float(unit_cost), 2),
            "waste_disposal_cost": round(float(waste_disposal_cost), 2),
            "overage_cost_total": round(c_o, 2),
            "shortage_penalty": round(c_u, 2),
            "perishability_hours": round(float(perishability_hours), 1),
            "max_daily_capacity": int(max_daily_capacity),
            "carryover_allowed": False,
            "horizon_services": 1,
        },
    }


def simulate_three_policies(
    forecast: dict,
    unit_cost: float,
    waste_disposal_cost: float,
    shortage_penalty: float,
    perishability_hours: float = 4.0,
    max_daily_capacity: int = 400,
    demand_multiplier: float = 1.0,
    custom_qty: int | None = None,
) -> dict:
    """
    FR-04 & NFR-02:
    Compare three standard preparation policies under transparent cost assumptions:
      1. Conservative (Waste-Min, p25)
      2. Balanced (Newsvendor Optimal)
      3. Service-First (Stockout-Min, p90)
    Optionally evaluates a 4th custom manager quantity.
    """
    rec = recommend_preparation_quantity(
        forecast=forecast,
        unit_cost=unit_cost,
        waste_disposal_cost=waste_disposal_cost,
        shortage_penalty=shortage_penalty,
        perishability_hours=perishability_hours,
        max_daily_capacity=max_daily_capacity,
        demand_multiplier=demand_multiplier,
    )

    p50 = rec["adjusted_p50"]
    sigma = rec["sigma"]

    q_conservative = int(min(max_daily_capacity, max(0, round(p50 - 0.674 * sigma))))
    q_balanced = rec["recommended_qty"]
    q_service_first = int(min(max_daily_capacity, max(0, round(p50 + 1.282 * sigma))))

    policies = [
        {
            "policy_id": "conservative",
            "policy_name": "Conservative (Waste-Min)",
            "target_quantile": "25th pct",
            **compute_expected_outcomes(
                q_conservative, p50, sigma, unit_cost, waste_disposal_cost, shortage_penalty
            ),
        },
        {
            "policy_id": "balanced",
            "policy_name": "Balanced (Newsvendor Optimal)",
            "target_quantile": f"{rec['critical_ratio']*100:.0f}th pct (CR)",
            **rec["expected_outcomes"],
        },
        {
            "policy_id": "service_first",
            "policy_name": "Service-First (Stockout-Min)",
            "target_quantile": "90th pct",
            **compute_expected_outcomes(
                q_service_first, p50, sigma, unit_cost, waste_disposal_cost, shortage_penalty
            ),
        },
    ]

    if custom_qty is not None:
        policies.append(
            {
                "policy_id": "custom",
                "policy_name": "Manager Custom Qty",
                "target_quantile": "Manual",
                **compute_expected_outcomes(
                    int(min(max_daily_capacity, max(0, custom_qty))),
                    p50,
                    sigma,
                    unit_cost,
                    waste_disposal_cost,
                    shortage_penalty,
                ),
            }
        )

    best_policy = min(policies[:3], key=lambda p: p["expected_total_cost"])

    return {
        "recommendation": rec,
        "policies": policies,
        "lowest_cost_policy": best_policy["policy_name"],
        "declared_assumptions": rec["declared_assumptions"],
    }
