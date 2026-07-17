"""Reference/lookup-data fixtures — the local stand-in for a downstream system's read API.

Deterministic (no randomness) so the whole corpus + every downstream fixture is
reproducible. Writes catalog_items/values/submitters/record_history CSVs into
``data/reference/``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

REFERENCE_DIR = Path(__file__).resolve().parent / "reference"

# --------------------------------------------------------------------------------------
# Submitters — 5 known + we leave room for an unknown-domain sender to test cold-start
# --------------------------------------------------------------------------------------
SUBMITTERS = [
    # submitter_id, name, email_domain, status, country
    ("SUB-001", "Müller Büromaterial GmbH", "muellerbuero.de", "known", "DE"),
    ("SUB-002", "Nordic Foods AB", "nordicfoods.se", "known", "SE"),
    ("SUB-003", "TechParts Ltd", "techparts.co.uk", "known", "GB"),
    ("SUB-004", "Bäckerei Schmidt", "baeckerei-schmidt.de", "known", "DE"),
    ("SUB-005", "Global Industrial SA", "globalind.fr", "known", "FR"),
]

# --------------------------------------------------------------------------------------
# Catalog items — spread across 4 categories so anomaly (never-seen-category) can fire
# --------------------------------------------------------------------------------------
CATALOG_ITEMS = [
    # code, name, category, unit, list_value
    ("OFF-A4-80", "Copy paper A4 80gsm (box of 5 reams)", "office_supplies", "box", 24.50),
    ("OFF-PEN-BL", "Ballpoint pen blue (pack of 50)", "office_supplies", "pack", 12.00),
    ("OFF-STAP-01", "Stapler heavy-duty", "office_supplies", "pcs", 18.90),
    ("OFF-FOLD-A4", "Lever arch folder A4 (pack of 10)", "office_supplies", "pack", 15.40),
    ("FOOD-FLR-25", "Wheat flour type 550 (25kg sack)", "food", "sack", 19.90),
    ("FOOD-SUG-25", "Fine sugar (25kg sack)", "food", "sack", 22.30),
    ("FOOD-COF-1K", "Arabica coffee beans (1kg)", "food", "kg", 14.75),
    ("ELEC-USB-C", "USB-C cable 2m (pack of 10)", "electronics", "pack", 39.00),
    ("ELEC-HDMI-2", "HDMI cable 2m (pack of 5)", "electronics", "pack", 27.50),
    ("ELEC-BAT-AA", "AA batteries (pack of 40)", "electronics", "pack", 21.00),
    ("IND-BOLT-M8", "Steel bolt M8 (box of 200)", "industrial", "box", 45.00),
    ("IND-GLOVE-L", "Safety gloves size L (pack of 12)", "industrial", "pack", 33.60),
    ("IND-LUBE-5L", "Industrial lubricant (5L canister)", "industrial", "canister", 58.00),
]

# --------------------------------------------------------------------------------------
# Per-submitter contract values (small discount off list for known submitters)
# --------------------------------------------------------------------------------------
CONTRACT_DISCOUNTS = {
    "SUB-001": 0.05,  # office supplies
    "SUB-002": 0.04,
    "SUB-003": 0.06,
    "SUB-004": 0.03,
    "SUB-005": 0.08,
}

# --------------------------------------------------------------------------------------
# Record history — gives each submitter a baseline so anomaly checks have signal.
# Kept intentionally category-consistent per submitter (Müller = office supplies, etc.)
# so a cross-category record reads as anomalous.
# --------------------------------------------------------------------------------------
HISTORY = [
    # record_id, submitter_id, code, quantity  (line_total computed from contract value)
    ("H-1001", "SUB-001", "OFF-A4-80", 20),
    ("H-1001", "SUB-001", "OFF-PEN-BL", 10),
    ("H-1002", "SUB-001", "OFF-A4-80", 25),
    ("H-1002", "SUB-001", "OFF-FOLD-A4", 8),
    ("H-1003", "SUB-001", "OFF-STAP-01", 5),
    ("H-1010", "SUB-002", "FOOD-FLR-25", 40),
    ("H-1010", "SUB-002", "FOOD-SUG-25", 30),
    ("H-1011", "SUB-002", "FOOD-COF-1K", 15),
    ("H-1012", "SUB-002", "FOOD-FLR-25", 50),
    ("H-1020", "SUB-003", "ELEC-USB-C", 12),
    ("H-1020", "SUB-003", "ELEC-HDMI-2", 8),
    ("H-1021", "SUB-003", "ELEC-BAT-AA", 20),
    ("H-1030", "SUB-004", "FOOD-FLR-25", 15),
    ("H-1030", "SUB-004", "FOOD-SUG-25", 10),
    ("H-1031", "SUB-004", "FOOD-COF-1K", 5),
    ("H-1040", "SUB-005", "IND-BOLT-M8", 30),
    ("H-1040", "SUB-005", "IND-GLOVE-L", 20),
    ("H-1041", "SUB-005", "IND-LUBE-5L", 12),
]


def _value_lookup() -> dict:
    return {code: value for code, _, _, _, value in CATALOG_ITEMS}


def _category_lookup() -> dict:
    return {code: cat for code, _, cat, _, _ in CATALOG_ITEMS}


def generate() -> None:
    REFERENCE_DIR.mkdir(parents=True, exist_ok=True)
    values = _value_lookup()
    cats = _category_lookup()

    # catalog items
    pd.DataFrame(CATALOG_ITEMS, columns=["code", "name", "category", "unit", "list_value"]).to_csv(
        REFERENCE_DIR / "catalog_items.csv", index=False
    )

    # submitters
    pd.DataFrame(SUBMITTERS, columns=["submitter_id", "name", "email_domain", "status", "country"]).to_csv(
        REFERENCE_DIR / "submitters.csv", index=False
    )

    # contract values: one row per (submitter, code)
    value_rows = []
    for sub_id, disc in CONTRACT_DISCOUNTS.items():
        for code, value in values.items():
            value_rows.append((code, sub_id, round(value * (1 - disc), 2)))
    pd.DataFrame(value_rows, columns=["code", "submitter_id", "unit_value"]).to_csv(
        REFERENCE_DIR / "values.csv", index=False
    )

    # record history with computed line totals (at contract value)
    hist_rows = []
    for record_id, sub_id, code, qty in HISTORY:
        unit = round(values[code] * (1 - CONTRACT_DISCOUNTS[sub_id]), 2)
        hist_rows.append((record_id, sub_id, code, cats[code], qty, round(unit * qty, 2)))
    pd.DataFrame(
        hist_rows, columns=["record_id", "submitter_id", "code", "category", "quantity", "line_total"]
    ).to_csv(REFERENCE_DIR / "record_history.csv", index=False)

    print(f"Reference fixtures written to {REFERENCE_DIR}")


if __name__ == "__main__":
    generate()
