# Dataset Source Manifest & Data Dictionary (ML-05)

## 1. Strict Provenance Classification Policy
To maintain academic integrity and prevent fabricated observations, every record in the Smart Canteen Food Waste Planner carries an explicit provenance tag:

| Provenance Tag | Meaning | Operational Reliability |
|---|---|---|
| `REAL_PUBLIC_REFERENCE` | Authentic, open-licensed datasets retrieved from Zenodo for real-world kitchen waste & portion pattern benchmarking. | Reference/benchmarking only (European kitchens/schools, not South Indian campus item counts). |
| `SYNTHETIC_DEMO` | Transparently generated 16-week South Indian campus canteen dataset (`data/demo/demo_south_indian_canteen.csv`) created solely to demonstrate all ML-05 pipelines without fabricating real observations. | Demo & pipeline verification only; clearly labelled in UI and reports. |
| `OBSERVED_SPOT_COUNT` | Genuinely observed spot counts or surprising-day logs entered by the student/canteen team (2+ days required under Option B). | Eligible for operational calibration once entered. |
| `CANTEEN_UPLOADED` | Canteen-approved daily operational records uploaded via CSV/XLSX (Option A or holdout evaluation). | Operational / evaluation records. |

---

## 2. Verified Public Reference Datasets Acquired

### Dataset A: URBAN-WASTE Food Tracking Device Dataset
- **Source File:** `data/external/urban_waste_food_tracking.csv`
- **Publisher / Project:** URBAN-WASTE Horizon 2020 Project (Zenodo Record `3355300`)
- **Verified URL / DOI:** `https://doi.org/10.5281/zenodo.3355300` (`https://zenodo.org/records/3355300`)
- **License:** Creative Commons Attribution 4.0 International (`CC-BY-4.0`)
- **Volume & Span:** 3,321 daily kitchen rows across 34 commercial/hotel kitchens (`2018-03-02` to `2018-11-21`, 0 null dates).
- **Relevant Fields:** `City / kitchen`, `Timestamp`, `Waste weight sum` (kg, 3,160 non-null, mean 37.80 kg), `portions, Breakfast` (396 non-null, mean 169.94), `portions, Lunch` (131 non-null, mean 148.32), `portions, Midday` (249 non-null), `portions, Whole day` (537 non-null).
- **Limitations:** Records aggregate kitchen portions and total waste mass in kg rather than individual Tamil Nadu menu items, `units_prepared`, `units_sold`, `leftover_units`, or campus exam/event flags. Some kitchens logged waste weight without portion counts on certain days.

### Dataset B: MOFWaste School Canteen Food Waste Dataset
- **Source File:** `data/external/mofwaste_school_canteens.xlsx`
- **Publisher / Authors:** Cristina Nava, Rui Pedro Almeida, Augusta Almeida, Rui Monteiro — Rio Neiva Environmental NGO (Zenodo Record `14999782`, published `2025-03-10`)
- **Verified URL / DOI:** `https://doi.org/10.5281/zenodo.14999782` (`https://zenodo.org/records/14999782`)
- **License:** Creative Commons Attribution 4.0 International (`CC-BY-4.0`)
- **Volume:** Aggregate monitoring across 6 school canteens in northern Portugal (`EBACO`, `EB Apúlia`, `EB Forjães`, `EBARS`, `ESHM`, `EB Foz Neiva`).
- **Key Empirical Benchmarks:** Total bio-waste 6,240.51 kg across monitored period; **Kitchen leftovers (`Cozinha - Sobras`) = 1,549.19 kg (~24.7% mean share, 15%–33% by school)**; Plate waste (`Refeitório - Não Consumido`) = 3,382.93 kg (~53%); Mean bio-waste per meal served = **95.5 g/meal** (27 g to 135 g).
- **Limitations:** Aggregate summary sheet per school rather than daily item-level demand logs; used strictly for waste-composition benchmarking and problem context.

---

## 3. Canonical Application & Upload Schema (`CanteenRecord`)

All CSV/XLSX uploads and the synthetic demo dataset adhere to the mandatory ML-05 schema:

| Column | Type | Allowed / Format | Description & Validation Rule |
|---|---|---|---|
| `service_date` | Date (`YYYY-MM-DD`) | Valid ISO date | Calendar date of canteen service. |
| `meal_slot` | String | `Breakfast`, `Lunch`, `Snacks`, `Dinner` | Service window. |
| `item_id` | String | Canonical slug (e.g., `TN_BF_IDLI`) | Unique menu item identifier. |
| `units_prepared` | Integer (`>= 0`) | Non-negative integer | Total units prepared for the service slot. |
| `units_sold` | Integer (`>= 0`) | Non-negative integer | Observed units sold at counter. |
| `leftover_units` | Integer (`>= 0`) | Non-negative integer | Unsold units remaining at end of service. |
| `price_band` | String | `Budget`, `Standard`, `Premium` | Price tier of the menu item. |
| `event_flag` | Integer (`0` or `1`) | Binary (`0` = Normal, `1` = Event) | Campus fest, seminar, symposium, or sports event indicator. |
| `day_type` | String | `Weekday`, `Weekend`, `Exam`, `Holiday`, `Rainy` | Operational day classification. |
| `data_provenance` *(optional on upload, auto-tagged)* | String | `SYNTHETIC_DEMO`, `OBSERVED_SPOT_COUNT`, `CANTEEN_UPLOADED` | Ensures strict separation of demo vs real records. |
| `other_movement_units` *(optional, default 0)* | Integer | Documented staff/tasting/spoilage transfer | Explains valid variance in `units_prepared = units_sold + leftover_units + other_movement_units`. |

### Derived Quality & Censoring Columns (Never Mutating Raw Input)
- `reconciliation_diff = units_prepared - (units_sold + leftover_units + other_movement_units)`
- `reconciliation_status`: `MATCH` (`diff == 0`) or `DISCREPANCY` (`diff != 0`)
- `stockout_censored`: `True` when `units_prepared > 0` AND `leftover_units == 0` AND `units_sold >= 0.98 * units_prepared` (indicating observed sales likely underestimate unconstrained true demand).
- `is_unusual_closure`: `True` when manually flagged by manager under NFR-03.
