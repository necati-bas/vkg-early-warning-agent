"""Generate synthetic automotive quality data with injected anomalies.

All supplier, plant, model and part names are fictional.

Output (data/csv/):
    suppliers.csv            supplier master data
    supplier_batches.csv     weekly deliveries incl. incoming inspection
    vehicles.csv             production records (one row per vehicle)
    vehicle_components.csv   which supplier batch went into which vehicle
    test_results.csv         end-of-line test measurements
    customer_feedback.csv    complaints after sale
    anomalies_ground_truth.json  the injected anomalies + measured effect (for evals)

Usage:
    python data/generate_data.py
"""

from __future__ import annotations

import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 42
PROD_START = date(2026, 1, 5)   # first production day (Monday)
PROD_END = date(2026, 6, 30)    # last production day
DATA_END = date(2026, 9, 30)    # "today" of the dataset; no events after this date
VEHICLES_PER_DAY = 25
OUT_DIR = Path(__file__).parent / "csv"

# --- Master data (fictional) -------------------------------------------------

SUPPLIERS = [
    # id, name, country, part_type
    ("SUP-01", "Supplier Alpha", "DE", "SEAL"),
    ("SUP-02", "Supplier Beta", "PL", "SEAL"),
    ("SUP-03", "Supplier Gamma", "CZ", "BRAKE_SENSOR"),
    ("SUP-04", "Supplier Delta", "HU", "BRAKE_SENSOR"),
    ("SUP-05", "Supplier Epsilon", "DE", "CONTROL_UNIT"),
    ("SUP-06", "Supplier Zeta", "RO", "WIRING_HARNESS"),
]

PART_TYPES = {
    "SEAL": "Door seal",
    "BRAKE_SENSOR": "Brake pad wear sensor",
    "CONTROL_UNIT": "Body control unit",
    "WIRING_HARNESS": "Wiring harness",
}

# Share of each supplier per part type
SUPPLIER_SHARE = {
    "SEAL": [("SUP-01", 0.6), ("SUP-02", 0.4)],
    "BRAKE_SENSOR": [("SUP-03", 0.5), ("SUP-04", 0.5)],
    "CONTROL_UNIT": [("SUP-05", 1.0)],
    "WIRING_HARNESS": [("SUP-06", 1.0)],
}

MODELS = [("Aurora", 0.5), ("Borealis", 0.3), ("Cirrus", 0.2)]
PLANT_LINES = [("PLANT-N", "L1"), ("PLANT-N", "L2"),
               ("PLANT-S", "L1"), ("PLANT-S", "L2"), ("PLANT-S", "L3")]

INSPECTION_SAMPLE = 80
INSPECTION_MAX_DEFECTS = 4   # more defects in the sample -> batch REJECTED
BASE_DEFECT_RATE = 0.01

TESTS = {
    # test_type: (unit, mean, sd, lower_limit, upper_limit)
    "WATER_TIGHTNESS": ("ml/min", 0.50, 0.12, None, 1.00),
    "BRAKE_SENSOR_CALIBRATION": ("mm", 5.00, 0.07, 4.75, 5.25),
    "ELECTRICAL_INSULATION": ("MOhm", 120.0, 9.0, 90.0, None),
}

BASE_FEEDBACK_RATE = 0.04
FEEDBACK_CATEGORIES = [("noise", 0.30), ("infotainment", 0.25), ("electrical", 0.18),
                       ("brake_warning", 0.10), ("water_ingress", 0.05), ("other", 0.12)]
FEEDBACK_TEXTS = {
    "noise": ["Rattling noise from the dashboard at low speed.",
              "Wind noise from the driver side above 100 km/h.",
              "Squeaking sound when driving over bumps."],
    "infotainment": ["Navigation freezes after a few minutes.",
                     "Phone connection drops repeatedly.",
                     "Display stays black after starting the car."],
    "electrical": ["Interior light flickers.",
                   "Window lifter stops halfway.",
                   "Battery warning appears without reason."],
    "brake_warning": ["Brake wear warning shows although pads are new.",
                      "Brake warning light comes on intermittently."],
    "water_ingress": ["Water on the floor mat after rain.",
                      "Damp smell inside, carpet wet near the door.",
                      "Water drips from the door frame after car wash."],
    "other": ["Paint scratch found at delivery.",
              "Seat adjustment feels stiff.",
              "Fuel cap hard to open."],
}

# --- Injected anomalies -------------------------------------------------------

# A1: one seal batch from Supplier Beta passes incoming inspection but is defective.
#     Vehicles built with it get water-ingress complaints weeks after sale.
A1_SUPPLIER = "SUP-02"
A1_DELIVERY = date(2026, 3, 2)
A1_COMPLAINT_RATE = 0.35

# A2: brake sensor calibration at end-of-line station PLANT-S/L3 drifts upward
#     until maintenance fixes it -> rising failure rate at that station only.
A2_PLANT, A2_LINE = "PLANT-S", "L3"
A2_DRIFT_START = date(2026, 5, 18)
A2_DRIFT_END = date(2026, 6, 12)   # maintenance date, drift gone afterwards
A2_DRIFT_PER_DAY = 0.012           # mm per calendar day

# A3: Supplier Delta's incoming-inspection defect rate rises steadily
#     (early warning: no customer impact yet, rejected batches are not used).
A3_SUPPLIER = "SUP-04"
A3_TREND_START = date(2026, 4, 27)
A3_DEFECT_RATE_AT_END = 0.09

rng = random.Random(SEED)


def weighted(choices):
    values, weights = zip(*choices)
    return rng.choices(values, weights=weights, k=1)[0]


def binomial(n, p):
    return sum(rng.random() < p for _ in range(n))


def batch_id(supplier_id, delivery):
    return f"B-{supplier_id.replace('-', '')}-{delivery:%Y%m%d}"


def production_days():
    d = PROD_START
    while d <= PROD_END:
        if d.weekday() < 5:
            yield d
        d += timedelta(days=1)


def defect_rate(supplier_id, delivery):
    if supplier_id == A3_SUPPLIER and delivery >= A3_TREND_START:
        progress = (delivery - A3_TREND_START).days / (PROD_END - A3_TREND_START).days
        return BASE_DEFECT_RATE + progress * (A3_DEFECT_RATE_AT_END - BASE_DEFECT_RATE)
    return BASE_DEFECT_RATE


def make_batches():
    """Weekly Monday deliveries per supplier, starting one week before production."""
    batches = []
    first = PROD_START - timedelta(days=7)
    for sup_id, _, _, part_type in SUPPLIERS:
        d = first
        while d <= PROD_END:
            defects = binomial(INSPECTION_SAMPLE, defect_rate(sup_id, d))
            batches.append({
                "batch_id": batch_id(sup_id, d),
                "supplier_id": sup_id,
                "part_type": part_type,
                "delivery_date": d.isoformat(),
                "quantity": rng.randint(400, 800),
                "inspection_sample_size": INSPECTION_SAMPLE,
                "inspection_defects": defects,
                "inspection_result": "REJECTED" if defects > INSPECTION_MAX_DEFECTS else "ACCEPTED",
            })
            d += timedelta(days=7)
    return batches


def active_batch(accepted_by_supplier, supplier_id, prod_day):
    """Most recent accepted batch delivered before the production day."""
    candidates = [b for b in accepted_by_supplier[supplier_id]
                  if date.fromisoformat(b["delivery_date"]) < prod_day]
    return candidates[-1]


def measure(test_type, plant, line, prod_day):
    unit, mean, sd, lo, hi = TESTS[test_type]
    value = rng.gauss(mean, sd)
    if (test_type == "BRAKE_SENSOR_CALIBRATION" and (plant, line) == (A2_PLANT, A2_LINE)
            and A2_DRIFT_START <= prod_day < A2_DRIFT_END):
        value += (prod_day - A2_DRIFT_START).days * A2_DRIFT_PER_DAY
    ok = (lo is None or value >= lo) and (hi is None or value <= hi)
    return round(value, 3), unit, lo, hi, "PASS" if ok else "FAIL"


def make_feedback(vehicle, category, earliest, latest, fid):
    fb_date = date.fromisoformat(vehicle["sale_date"]) + timedelta(days=rng.randint(earliest, latest))
    if fb_date > DATA_END:
        return None
    return {
        "feedback_id": f"FB-{fid:06d}",
        "vehicle_id": vehicle["vehicle_id"],
        "feedback_date": fb_date.isoformat(),
        "channel": weighted([("dealer", 0.6), ("hotline", 0.25), ("app", 0.15)]),
        "category": category,
        "severity": rng.choice([1, 2, 3]) if category != "water_ingress" else rng.choice([2, 3]),
        "text": rng.choice(FEEDBACK_TEXTS[category]),
    }


def generate():
    batches = make_batches()
    accepted = {s[0]: [] for s in SUPPLIERS}
    for b in batches:
        if b["inspection_result"] == "ACCEPTED":
            accepted[b["supplier_id"]].append(b)

    a1_batch = batch_id(A1_SUPPLIER, A1_DELIVERY)
    vehicles, components, tests, feedback = [], [], [], []
    a1_vehicles = set()
    vid = tid = fid = 0

    for day in production_days():
        for _ in range(VEHICLES_PER_DAY):
            vid += 1
            plant, line = rng.choice(PLANT_LINES)
            vehicle = {
                "vehicle_id": f"VH-{vid:06d}",
                "model": weighted(MODELS),
                "plant": plant,
                "line": line,
                "production_date": day.isoformat(),
                "sale_date": (day + timedelta(days=rng.randint(10, 45))).isoformat(),
            }
            vehicles.append(vehicle)

            for part_type, shares in SUPPLIER_SHARE.items():
                sup = weighted(shares)
                b = active_batch(accepted, sup, day)
                components.append({"vehicle_id": vehicle["vehicle_id"],
                                   "part_type": part_type, "batch_id": b["batch_id"]})
                if b["batch_id"] == a1_batch:
                    a1_vehicles.add(vehicle["vehicle_id"])

            for test_type in TESTS:
                tid += 1
                value, unit, lo, hi, result = measure(test_type, plant, line, day)
                tests.append({
                    "test_id": f"T-{tid:07d}",
                    "vehicle_id": vehicle["vehicle_id"],
                    "test_type": test_type,
                    "station_id": f"{plant}-{line}-EOL",
                    "test_date": day.isoformat(),
                    "measured_value": value,
                    "unit": unit,
                    "lower_limit": "" if lo is None else lo,
                    "upper_limit": "" if hi is None else hi,
                    "result": result,
                })

            # Baseline complaints
            if rng.random() < BASE_FEEDBACK_RATE:
                fid += 1
                fb = make_feedback(vehicle, weighted(FEEDBACK_CATEGORIES), 5, 200, fid)
                if fb:
                    feedback.append(fb)
            # A1: latent seal defect -> water ingress weeks after sale
            if vehicle["vehicle_id"] in a1_vehicles and rng.random() < A1_COMPLAINT_RATE:
                fid += 1
                fb = make_feedback(vehicle, "water_ingress", 20, 90, fid)
                if fb:
                    feedback.append(fb)

    feedback.sort(key=lambda f: (f["feedback_date"], f["feedback_id"]))
    suppliers = [{"supplier_id": s[0], "name": s[1], "country": s[2], "part_type": s[3],
                  "part_description": PART_TYPES[s[3]]} for s in SUPPLIERS]
    truth = ground_truth(batches, vehicles, tests, feedback, a1_batch, a1_vehicles)
    return {
        "suppliers": suppliers,
        "supplier_batches": batches,
        "vehicles": vehicles,
        "vehicle_components": components,
        "test_results": tests,
        "customer_feedback": feedback,
    }, truth


def ground_truth(batches, vehicles, tests, feedback, a1_batch, a1_vehicles):
    """Measure the effect of each injected anomaly in the generated data."""
    water = [f for f in feedback if f["category"] == "water_ingress"]
    water_a1 = {f["vehicle_id"] for f in water if f["vehicle_id"] in a1_vehicles}
    water_other = {f["vehicle_id"] for f in water if f["vehicle_id"] not in a1_vehicles}

    station = f"{A2_PLANT}-{A2_LINE}-EOL"
    calib = [t for t in tests if t["test_type"] == "BRAKE_SENSOR_CALIBRATION"]

    def fail_rate(rows):
        return round(sum(r["result"] == "FAIL" for r in rows) / len(rows), 4) if rows else None

    in_window = [t for t in calib if t["station_id"] == station
                 and A2_DRIFT_START.isoformat() <= t["test_date"] < A2_DRIFT_END.isoformat()]
    outside = [t for t in calib if not (t["station_id"] == station
               and A2_DRIFT_START.isoformat() <= t["test_date"] < A2_DRIFT_END.isoformat())]

    delta = [b for b in batches if b["supplier_id"] == A3_SUPPLIER]
    rejects_by_month = {}
    for b in delta:
        month = b["delivery_date"][:7]
        rejects_by_month.setdefault(month, {"batches": 0, "rejected": 0, "defects": 0})
        rejects_by_month[month]["batches"] += 1
        rejects_by_month[month]["defects"] += b["inspection_defects"]
        rejects_by_month[month]["rejected"] += b["inspection_result"] == "REJECTED"

    return {
        "dataset": {"seed": SEED, "production_start": PROD_START.isoformat(),
                    "production_end": PROD_END.isoformat(), "data_end": DATA_END.isoformat(),
                    "vehicles": len(vehicles)},
        "anomalies": [
            {
                "id": "A1",
                "type": "defective_supplier_batch",
                "description": "Seal batch from Supplier Beta passed incoming inspection but "
                               "causes water-ingress complaints weeks after sale.",
                "supplier_id": A1_SUPPLIER,
                "batch_id": a1_batch,
                "part_type": "SEAL",
                "affected_vehicles": len(a1_vehicles),
                "vehicles_with_water_complaint": len(water_a1),
                "water_complaint_rate_affected": round(len(water_a1) / len(a1_vehicles), 4),
                "water_complaint_rate_other": round(len(water_other) / (len(vehicles) - len(a1_vehicles)), 4),
            },
            {
                "id": "A2",
                "type": "test_station_drift",
                "description": "Brake sensor calibration at one end-of-line station drifts "
                               "upward until maintenance; failure rate rises at this station only.",
                "station_id": station,
                "test_type": "BRAKE_SENSOR_CALIBRATION",
                "drift_start": A2_DRIFT_START.isoformat(),
                "drift_end": A2_DRIFT_END.isoformat(),
                "fail_rate_station_in_window": fail_rate(in_window),
                "fail_rate_elsewhere": fail_rate(outside),
            },
            {
                "id": "A3",
                "type": "supplier_quality_trend",
                "description": "Incoming-inspection defects of Supplier Delta rise steadily; "
                               "rejected batches are not used, so no customer impact yet.",
                "supplier_id": A3_SUPPLIER,
                "trend_start": A3_TREND_START.isoformat(),
                "inspection_by_month": rejects_by_month,
            },
        ],
    }


def write_csv(name, rows):
    path = OUT_DIR / f"{name}.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return path


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tables, truth = generate()
    for name, rows in tables.items():
        write_csv(name, rows)
        print(f"{name:<20} {len(rows):>6} rows")
    (OUT_DIR / "anomalies_ground_truth.json").write_text(json.dumps(truth, indent=2) + "\n")
    print("\nInjected anomalies:")
    for a in truth["anomalies"]:
        details = {k: v for k, v in a.items() if k not in ("id", "type", "description")}
        print(f"  {a['id']} {a['type']}: {json.dumps(details)}")


if __name__ == "__main__":
    main()
