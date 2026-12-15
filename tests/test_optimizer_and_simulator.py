from app.services.optimizer import recommend_preparation_quantity, simulate_three_policies


def test_at03_shortage_penalty_increases_qty_and_reduces_lost_sales():
    fc = {"p10": 150.0, "p50": 180.0, "p90": 215.0, "uncertainty_std": 25.0, "recent_censored_rate": 0.1}
    low_pen = simulate_three_policies(fc, unit_cost=20.0, waste_disposal_cost=2.0, shortage_penalty=10.0, perishability_hours=4.0, max_daily_capacity=400)
    high_pen = simulate_three_policies(fc, unit_cost=20.0, waste_disposal_cost=2.0, shortage_penalty=70.0, perishability_hours=4.0, max_daily_capacity=400)

    r_low = low_pen["recommendation"]
    r_high = high_pen["recommendation"]
    assert r_high["critical_ratio"] > r_low["critical_ratio"]
    assert r_high["recommended_qty"] > r_low["recommended_qty"]
    assert r_high["expected_outcomes"]["expected_lost_sales_units"] < r_low["expected_outcomes"]["expected_lost_sales_units"]
    assert r_high["expected_outcomes"]["expected_waste_units"] > r_low["expected_outcomes"]["expected_waste_units"]


def test_nfr01_capacity_and_perishability_clamp():
    fc = {"p10": 350.0, "p50": 420.0, "p90": 490.0, "uncertainty_std": 50.0, "recent_censored_rate": 0.0}
    rec = recommend_preparation_quantity(
        fc, unit_cost=10.0, waste_disposal_cost=1.0, shortage_penalty=60.0, perishability_hours=2.5, max_daily_capacity=380
    )
    assert rec["recommended_qty"] == 380
    assert rec["capacity_capped"] is True
    assert rec["declared_assumptions"]["carryover_allowed"] is False


def test_three_policies_ordered_quantities():
    fc = {"p10": 100.0, "p50": 130.0, "p90": 160.0, "uncertainty_std": 22.0, "recent_censored_rate": 0.0}
    sim = simulate_three_policies(fc, unit_cost=15.0, waste_disposal_cost=2.0, shortage_penalty=25.0, max_daily_capacity=300, custom_qty=135)
    policies = {p["policy_id"]: p for p in sim["policies"]}
    assert len(policies) == 4
    assert policies["conservative"]["prep_qty"] < policies["balanced"]["prep_qty"] < policies["service_first"]["prep_qty"]
