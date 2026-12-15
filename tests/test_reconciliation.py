import pandas as pd
from app.services.data_pipeline import compute_derived_flags, validate_and_parse_dataframe


def test_reconciliation_match_and_documented_movement():
    diff, status, censored = compute_derived_flags(100, 80, 20, 0)
    assert diff == 0
    assert status == "MATCH"
    assert censored is False

    # Documented staff meal transfer (10 units) reconciles cleanly
    diff2, status2, censored2 = compute_derived_flags(110, 80, 20, 10)
    assert diff2 == 0
    assert status2 == "MATCH"
    assert censored2 is False


def test_reconciliation_discrepancy_and_stockout_censoring():
    diff, status, censored = compute_derived_flags(120, 100, 14, 0)
    assert diff == 6
    assert status == "DISCREPANCY"
    assert censored is False

    # Stock-out when leftover == 0 and sold >= 98% of prepared
    diff_so, status_so, censored_so = compute_derived_flags(200, 200, 0, 0)
    assert diff_so == 0
    assert status_so == "MATCH"
    assert censored_so is True


def test_schema_validation_catches_bad_rows_without_mutating_valid():
    df = pd.DataFrame([
        {
            "service_date": "2026-10-01",
            "meal_slot": "Breakfast",
            "item_id": "TN_BF_IDLI",
            "units_prepared": 200,
            "units_sold": 200,
            "leftover_units": 0,
            "price_band": "Budget",
            "event_flag": 0,
            "day_type": "Weekday",
        },
        {
            "service_date": "not-a-date",
            "meal_slot": "Breakfast",
            "item_id": "TN_BF_DOSA",
            "units_prepared": -5,
            "units_sold": 10,
            "leftover_units": 0,
            "price_band": "Standard",
            "event_flag": 0,
            "day_type": "Weekday",
        },
    ])
    parsed = validate_and_parse_dataframe(df, default_provenance="OBSERVED_SPOT_COUNT")
    assert parsed["summary"]["valid_count"] == 1
    assert parsed["summary"]["error_count"] == 1
    assert parsed["summary"]["censored_count"] == 1
    assert parsed["valid_rows"][0]["data_provenance"] == "OBSERVED_SPOT_COUNT"
