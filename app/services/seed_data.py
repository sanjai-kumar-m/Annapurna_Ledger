from datetime import date, timedelta
from pathlib import Path
import numpy as np
import pandas as pd

from app.models import AppSetting, CanteenRecord, ClosureDay, MenuItem, db
from app.services.data_pipeline import compute_derived_flags

# Illustrative South Indian / Tamil Nadu starter menu.
# All numeric prices/costs/penalties are ILLUSTRATIVE_STARTER placeholders
# and must be confirmed or replaced by the canteen admin before live use.
STARTER_MENU_ITEMS = [
    # Breakfast
    ("TN_BF_IDLI", "Idli (2 pcs)", "இட்லி", "Tiffin", "Veg", "Breakfast", "Budget", 20.0, 9.0, 1.5, 16.0, 5.0, 500, True),
    ("TN_BF_DOSA", "Plain / Roast Dosa", "தோசை", "Tiffin", "Veg", "Breakfast", "Standard", 35.0, 15.0, 2.0, 24.0, 3.0, 400, True),
    ("TN_BF_PONGAL", "Ven Pongal", "வெண் பொங்கல்", "Tiffin", "Veg", "Breakfast", "Standard", 35.0, 16.0, 2.5, 22.0, 4.0, 300, True),
    ("TN_BF_UPMA", "Rava Upma", "உப்புமா", "Tiffin", "Veg", "Breakfast", "Budget", 25.0, 11.0, 2.0, 14.0, 4.0, 240, True),
    ("TN_BF_POORI", "Poori Masala (2 pcs)", "பூரி கிழங்கு", "Tiffin", "Veg", "Breakfast", "Standard", 40.0, 19.0, 2.5, 25.0, 3.0, 280, True),
    ("TN_BF_VADA", "Uzhunthu Vada", "வடை", "Snack", "Veg", "Breakfast", "Budget", 15.0, 7.0, 1.0, 12.0, 4.0, 350, True),
    ("TN_BF_UTHAPPAM", "Onion Uthappam", "ஊத்தப்பம்", "Tiffin", "Veg", "Breakfast", "Standard", 40.0, 18.0, 2.0, 22.0, 3.0, 220, True),
    ("TN_BF_KICHADI", "Rava Kichadi", "ரவா கிச்சடி", "Tiffin", "Veg", "Breakfast", "Budget", 30.0, 13.0, 2.0, 16.0, 4.0, 220, True),

    # Lunch
    ("TN_LN_STEAMED_RICE", "Steamed Rice", "சாதம்", "Rice Meal", "Veg", "Lunch", "Budget", 30.0, 12.0, 2.0, 20.0, 4.5, 450, True),
    ("TN_LN_SAMBAR_RICE", "Sambar Rice", "சாம்பார் சாதம்", "Rice Meal", "Veg", "Lunch", "Standard", 45.0, 21.0, 3.0, 28.0, 4.0, 420, True),
    ("TN_LN_RASAM_RICE", "Rasam Rice", "ரசம் சாதம்", "Rice Meal", "Veg", "Lunch", "Budget", 35.0, 15.0, 2.0, 18.0, 4.0, 280, True),
    ("TN_LN_CURD_RICE", "Curd Rice", "தயிர் சாதம்", "Rice Meal", "Veg", "Lunch", "Budget", 35.0, 16.0, 2.5, 22.0, 3.5, 360, True),
    ("TN_LN_LEMON_RICE", "Lemon Rice", "எலுமிச்சை சாதம்", "Rice Meal", "Veg", "Lunch", "Standard", 40.0, 18.0, 2.0, 22.0, 4.5, 280, True),
    ("TN_LN_TAMARIND_RICE", "Puliyodarai (Tamarind Rice)", "புளியோதரை", "Rice Meal", "Veg", "Lunch", "Standard", 40.0, 18.0, 2.0, 22.0, 5.0, 260, True),
    ("TN_LN_TOMATO_RICE", "Tomato Rice", "தக்காளி சாதம்", "Rice Meal", "Veg", "Lunch", "Standard", 40.0, 18.0, 2.0, 22.0, 4.0, 260, True),
    ("TN_LN_VEG_BIRYANI", "Vegetable Biryani", "காய்கறி பிரியாணி", "Rice Meal", "Veg", "Lunch", "Premium", 65.0, 32.0, 4.0, 40.0, 4.0, 380, True),
    ("TN_LN_CHAPATI_KURMA", "Chapati with Kurma", "சப்பாத்தி குருமா", "Breads & Sides", "Veg", "Lunch", "Standard", 45.0, 21.0, 2.5, 26.0, 4.5, 320, True),

    # Snacks / Evening
    ("TN_SN_MEDU_VADA", "Medu Vada", "மெது வடை", "Snack", "Veg", "Snacks", "Budget", 15.0, 7.0, 1.0, 13.0, 3.5, 380, True),
    ("TN_SN_BAJJI", "Vazhakkai / Chilli Bajji", "பஜ்ஜி", "Snack", "Veg", "Snacks", "Budget", 15.0, 7.0, 1.0, 12.0, 3.0, 360, True),
    ("TN_SN_BONDA", "Mysore / Aloo Bonda", "போண்டா", "Snack", "Veg", "Snacks", "Budget", 15.0, 7.5, 1.0, 12.0, 3.0, 320, True),
    ("TN_SN_SUNDAL", "Beach Sundal", "சுண்டல்", "Snack", "Veg", "Snacks", "Budget", 20.0, 9.0, 1.5, 13.0, 4.5, 240, True),
    ("TN_SN_SAMOSA", "Crispy Veg Samosa", "சமோசா", "Snack", "Veg", "Snacks", "Budget", 20.0, 9.5, 1.5, 16.0, 4.0, 420, True),
    ("TN_SN_TEA", "Masala / Ginger Tea", "தேநீர்", "Beverage", "Veg", "Snacks", "Budget", 12.0, 5.0, 0.5, 11.0, 2.5, 650, True),
    ("TN_SN_COFFEE", "Madras Filter Coffee", "பில்டர் காபி", "Beverage", "Veg", "Snacks", "Standard", 18.0, 8.0, 0.8, 16.0, 2.5, 550, True),
    ("TN_SN_BUTTERMILK", "Spiced Buttermilk (Neer Mor)", "மோர்", "Beverage", "Veg", "Snacks", "Budget", 12.0, 4.5, 0.5, 10.0, 3.5, 340, True),

    # Optional Dinner (inactive by default until canteen enables Dinner slot)
    ("TN_DN_IDLI", "Dinner Idli (2 pcs)", "இரவு இட்லி", "Tiffin", "Veg", "Dinner", "Budget", 20.0, 9.0, 1.5, 16.0, 4.5, 320, False),
    ("TN_DN_DOSA", "Dinner Dosa", "இரவு தோசை", "Tiffin", "Veg", "Dinner", "Standard", 35.0, 15.0, 2.0, 24.0, 3.0, 300, False),
    ("TN_DN_CHAPATI", "Dinner Chapati", "இரவு சப்பாத்தி", "Breads & Sides", "Veg", "Dinner", "Standard", 40.0, 18.0, 2.0, 24.0, 4.5, 280, False),
    ("TN_DN_PAROTTA", "Malabar / Madurai Parotta", "பரோட்டா", "Breads & Sides", "Veg", "Dinner", "Standard", 45.0, 21.0, 2.5, 26.0, 4.0, 280, False),
    ("TN_DN_VEG_KURMA", "Vegetable Kurma (Side)", "காய்கறி குருமா", "Breads & Sides", "Veg", "Dinner", "Standard", 35.0, 16.0, 2.5, 20.0, 4.0, 260, False),
]


def seed_default_settings(team_id: str = "UNASSIGNED", mentor_name: str = "UNASSIGNED"):
    defaults = {
        "dinner_enabled": "false",
        "non_veg_enabled": "false",
        "safety_carryover_allowed": "false",
        "default_horizon_days": "1",
        "team_id": team_id or "UNASSIGNED",
        "mentor_name": mentor_name or "UNASSIGNED",
    }
    for k, v in defaults.items():
        if not db.session.get(AppSetting, k):
            db.session.add(AppSetting(key=k, value=v))
    db.session.commit()


def seed_starter_menu():
    """Insert illustrative Tamil Nadu starter menu items if menu table is empty."""
    if MenuItem.query.count() > 0:
        return 0
    count = 0
    for row in STARTER_MENU_ITEMS:
        (
            item_id, name, local_name, category, dietary_type, meal_slot,
            price_band, selling_price, unit_cost, waste_disposal_cost,
            shortage_penalty, perishability_hours, max_daily_capacity, is_active,
        ) = row
        db.session.add(
            MenuItem(
                item_id=item_id,
                name=name,
                local_name=local_name,
                category=category,
                dietary_type=dietary_type,
                meal_slot=meal_slot,
                price_band=price_band,
                selling_price=selling_price,
                unit_cost=unit_cost,
                waste_disposal_cost=waste_disposal_cost,
                shortage_penalty=shortage_penalty,
                perishability_hours=perishability_hours,
                max_daily_capacity=max_daily_capacity,
                is_active=is_active,
                approval_status="ILLUSTRATIVE_STARTER",
            )
        )
        count += 1
    db.session.commit()
    return count


def generate_synthetic_demo_dataframe(
    start_date: date = date(2026, 8, 17), num_days: int = 112, seed: int = 42
) -> pd.DataFrame:
    """
    Generate a clearly labelled SYNTHETIC_DEMO dataset across 16 weeks (112 days)
    for active Breakfast, Lunch, and Snacks items.
    Includes realistic campus day types, events, 2 unusual closure days,
    stock-out censored days, and 4 explicit inventory discrepancy rows.
    """
    rng = np.random.default_rng(seed)

    base_demands = {
        "TN_BF_IDLI": 260,
        "TN_BF_DOSA": 185,
        "TN_BF_PONGAL": 135,
        "TN_BF_UPMA": 85,
        "TN_BF_POORI": 130,
        "TN_BF_VADA": 195,
        "TN_BF_UTHAPPAM": 95,
        "TN_BF_KICHADI": 90,
        "TN_LN_STEAMED_RICE": 210,
        "TN_LN_SAMBAR_RICE": 225,
        "TN_LN_RASAM_RICE": 120,
        "TN_LN_CURD_RICE": 175,
        "TN_LN_LEMON_RICE": 135,
        "TN_LN_TAMARIND_RICE": 125,
        "TN_LN_TOMATO_RICE": 130,
        "TN_LN_VEG_BIRYANI": 215,
        "TN_LN_CHAPATI_KURMA": 155,
        "TN_SN_MEDU_VADA": 195,
        "TN_SN_BAJJI": 165,
        "TN_SN_BONDA": 140,
        "TN_SN_SUNDAL": 110,
        "TN_SN_SAMOSA": 230,
        "TN_SN_TEA": 340,
        "TN_SN_COFFEE": 285,
        "TN_SN_BUTTERMILK": 145,
    }

    item_meta = {
        r[0]: (r[5], r[6], r[12]) for r in STARTER_MENU_ITEMS if r[13]
    }

    # Explicit calendar markers for realistic campus scenarios
    closure_dates = {
        start_date + timedelta(days=38): "Campus Maintenance & Water Shutdown (Unusual Closure)",
        start_date + timedelta(days=81): "Unscheduled Regional Holiday (Unusual Closure)",
    }
    event_offsets = {9, 10, 23, 31, 45, 58, 72, 87, 101}
    exam_ranges = [(35, 42), (77, 84)]
    rainy_offsets = {12, 18, 27, 48, 63, 74, 92, 104}

    rows = []
    for offset in range(num_days):
        d = start_date + timedelta(days=offset)
        wd = d.weekday()  # 0=Mon..6=Sun

        is_closure = d in closure_dates
        event_flag = 1 if (offset in event_offsets and not is_closure) else 0

        if is_closure:
            day_type = "Holiday"
        elif any(lo <= offset <= hi for lo, hi in exam_ranges) and wd < 6:
            day_type = "Exam"
        elif wd >= 5:
            day_type = "Weekend"
        elif offset in rainy_offsets:
            day_type = "Rainy"
        else:
            day_type = "Weekday"

        # Base weekday seasonality
        wd_mult = {0: 1.06, 1: 1.03, 2: 1.00, 3: 1.02, 4: 0.96, 5: 0.58, 6: 0.28}[wd]

        for item_id, base in base_demands.items():
            meal_slot, price_band, max_cap = item_meta[item_id]

            if is_closure:
                rows.append({
                    "service_date": d.isoformat(),
                    "meal_slot": meal_slot,
                    "item_id": item_id,
                    "units_prepared": 0,
                    "units_sold": 0,
                    "leftover_units": 0,
                    "other_movement_units": 0,
                    "price_band": price_band,
                    "event_flag": 0,
                    "day_type": day_type,
                    "data_provenance": "SYNTHETIC_DEMO",
                    "notes": closure_dates[d],
                })
                continue

            mult = wd_mult
            # Subtle semester ramp-up trend
            mult *= 1.0 + 0.05 * np.sin(2 * np.pi * offset / 56.0)

            if day_type == "Exam":
                if item_id in ("TN_SN_TEA", "TN_SN_COFFEE", "TN_BF_IDLI", "TN_LN_CURD_RICE"):
                    mult *= 1.16
                else:
                    mult *= 0.90
            elif day_type == "Rainy":
                if item_id in ("TN_SN_TEA", "TN_SN_COFFEE", "TN_SN_BAJJI", "TN_SN_BONDA", "TN_BF_PONGAL"):
                    mult *= 1.24
                elif item_id in ("TN_SN_BUTTERMILK", "TN_LN_CURD_RICE"):
                    mult *= 0.62
            if event_flag == 1:
                if item_id in ("TN_LN_VEG_BIRYANI", "TN_SN_SAMOSA", "TN_SN_COFFEE", "TN_BF_DOSA", "TN_SN_TEA"):
                    mult *= 1.32
                else:
                    mult *= 1.15

            true_demand = max(
                5,
                int(round(rng.normal(base * mult, max(6.0, base * mult * 0.09)))),
            )

            # Kitchen prep manager heuristic (~10-15% stock-out rate normally; higher on event surges)
            prep_noise = rng.normal(1.09, 0.05)
            if event_flag == 1:
                if item_id in ("TN_LN_VEG_BIRYANI", "TN_SN_SAMOSA", "TN_BF_IDLI"):
                    # Manager increases prep for event (+14% to +20%), yet demand (+32%) still causes stock-outs
                    prep_noise = rng.uniform(1.14, 1.22)
                else:
                    prep_noise = rng.uniform(1.12, 1.20)
            elif item_id in ("TN_BF_IDLI", "TN_LN_VEG_BIRYANI", "TN_SN_SAMOSA") and rng.random() < 0.12:
                prep_noise = rng.uniform(0.90, 0.98)

            units_prepared = int(min(max_cap, max(8, round(base * wd_mult * prep_noise))))
            units_sold = int(min(units_prepared, true_demand))
            leftover_units = int(max(0, units_prepared - units_sold))
            other_movement = 0
            note = "Synthetic demo service log"

            # Inject 4 clean reconciliation discrepancy cases for FR-01 demonstration
            if offset == 14 and item_id == "TN_BF_DOSA":
                leftover_units = max(0, leftover_units - 6)
                note = "Synthetic discrepancy sample: 6 unrecorded leftover units"
            elif offset == 33 and item_id == "TN_LN_SAMBAR_RICE":
                units_sold = units_sold + 4
                note = "Synthetic discrepancy sample: till overcount (+4)"
            elif offset == 61 and item_id == "TN_SN_SAMOSA":
                leftover_units = max(0, leftover_units - 5)
                note = "Synthetic discrepancy sample: missing waste weigh-out (-5)"
            elif offset == 95 and item_id == "TN_BF_IDLI":
                other_movement = 10  # Documented staff meal transfer -> should RECONCILE!
                units_prepared += 10
                note = "Documented staff tiffin transfer (10 units)"

            rows.append({
                "service_date": d.isoformat(),
                "meal_slot": meal_slot,
                "item_id": item_id,
                "units_prepared": units_prepared,
                "units_sold": units_sold,
                "leftover_units": leftover_units,
                "other_movement_units": other_movement,
                "price_band": price_band,
                "event_flag": event_flag,
                "day_type": day_type,
                "data_provenance": "SYNTHETIC_DEMO",
                "notes": note,
            })

    return pd.DataFrame(rows)


def write_demo_csv_files(demo_dir: Path):
    demo_dir.mkdir(parents=True, exist_ok=True)
    df = generate_synthetic_demo_dataframe()
    demo_csv = demo_dir / "demo_south_indian_canteen.csv"
    df.to_csv(demo_csv, index=False)

    # Empty upload template for genuine observed spot counts (Option B)
    template_cols = [
        "service_date",
        "meal_slot",
        "item_id",
        "units_prepared",
        "units_sold",
        "leftover_units",
        "price_band",
        "event_flag",
        "day_type",
        "other_movement_units",
        "notes",
    ]
    pd.DataFrame(columns=template_cols).to_csv(
        demo_dir / "observed_spot_counts_template.csv", index=False
    )
    return demo_csv


def seed_demo_records_if_empty(demo_dir: Path):
    """Populate database with clearly labelled SYNTHETIC_DEMO records & sample closures if empty."""
    if CanteenRecord.query.count() > 0:
        return 0

    demo_csv = demo_dir / "demo_south_indian_canteen.csv"
    if not demo_csv.exists():
        write_demo_csv_files(demo_dir)

    df = pd.read_csv(demo_csv)
    objects = []
    for row in df.to_dict(orient="records"):
        s_date = date.fromisoformat(str(row["service_date"]))
        diff, status, censored = compute_derived_flags(
            int(row["units_prepared"]),
            int(row["units_sold"]),
            int(row["leftover_units"]),
            int(row.get("other_movement_units", 0) or 0),
        )
        objects.append(
            CanteenRecord(
                service_date=s_date,
                meal_slot=str(row["meal_slot"]),
                item_id=str(row["item_id"]),
                units_prepared=int(row["units_prepared"]),
                units_sold=int(row["units_sold"]),
                leftover_units=int(row["leftover_units"]),
                other_movement_units=int(row.get("other_movement_units", 0) or 0),
                price_band=str(row["price_band"]),
                event_flag=int(row["event_flag"]),
                day_type=str(row["day_type"]),
                data_provenance="SYNTHETIC_DEMO",
                upload_batch_id="SEED_SYNTHETIC_DEMO_V1",
                reconciliation_diff=diff,
                reconciliation_status=status,
                stockout_censored=censored,
                notes=str(row.get("notes", "") or ""),
            )
        )
    db.session.bulk_save_objects(objects)

    # Seed the 2 unusual closure days from the synthetic demo calendar
    if ClosureDay.query.count() == 0:
        start_date = date(2026, 8, 17)
        db.session.add(
            ClosureDay(
                closure_date=start_date + timedelta(days=38),
                meal_slot="ALL",
                reason="Campus Maintenance & Water Shutdown (Demo Closure)",
                marked_by="system_seed",
            )
        )
        db.session.add(
            ClosureDay(
                closure_date=start_date + timedelta(days=81),
                meal_slot="ALL",
                reason="Unscheduled Regional Holiday (Demo Closure)",
                marked_by="system_seed",
            )
        )
    db.session.commit()
    return len(objects)
