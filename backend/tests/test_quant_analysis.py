from __future__ import annotations

from app.services.quant_engine import analyze_region_tables
from app.services.sample_data import load_china_sample_dataset


def test_deterministic_pandas_analysis_calculates_exact_deltas(isolated_env):
    db = isolated_env
    load_china_sample_dataset(db)

    res = analyze_region_tables(db=db, region="China")
    assert res["tables_analyzed"] >= 3
    assert len(res["citations"]) >= 3

    # Only v2_FINAL should be analyzed (v1_DRAFT must be excluded via is_latest==True)
    filenames = {c["filename"] for c in res["citations"]}
    assert any("v2_FINAL" in fn for fn in filenames)
    assert not any("v1_DRAFT" in fn for fn in filenames)

    # Find the China_Monthly_Sales table summary (only 1 active!)
    sales_tables = [t for t in res["table_summaries"] if "China_Monthly_Sales" in t["location_label"]]
    assert len(sales_tables) == 1
    st = sales_tables[0]

    # Sep 2026 total Sales Value = 4450000 + 3780000 + 3020000 = 11,250,000
    # Oct 2026 total Sales Value = 3580000 + 3290000 + 2650000 = 9,520,000
    # Change = -1,730,000 (-15.38%)
    val_comp = [c for c in st["period_comparisons"] if "Sales Value" in c["metric"]][0]
    assert val_comp["previous_period"] == "2026-09"
    assert val_comp["current_period"] == "2026-10"
    assert val_comp["previous_value"] == 11250000.0
    assert val_comp["current_value"] == 9520000.0
    assert val_comp["absolute_change"] == -1730000.0
    assert val_comp["pct_change"] == -15.38

    # Check inventory high DOH anomaly (>60 days)
    inv_tables = [t for t in res["table_summaries"] if "China_Inventory_DOH" in t["location_label"]]
    assert len(inv_tables) == 1
    assert any("High inventory buildup" in a for a in inv_tables[0]["anomalies"])
