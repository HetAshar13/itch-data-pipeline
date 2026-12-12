import json
import pandas as pd
import pytest
from itch_data_pipeline.analytics import liquidityiq as lib

DAY = "2019-12-30"
DEMO = lib.load_liquidityiq_demo()
BOOK = next(x for x in DEMO["execution_snapshots"] if x["symbol"] == "QQQ")


def quote(i, **kwargs):
    return dict(BOOK, sequence_number=i, snapshot_number=i, **kwargs)


def store(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(path, index=False)


def book(root, rows):
    path = lib.lob_snapshots_parquet_path(root, DAY, "QQQ")
    store(path, rows)
    return path


@pytest.mark.parametrize("reverse", [True, False])
def test_time_ties(tmp_path, reverse):
    book(tmp_path, [quote(i) for i in sorted(range(1, 22), reverse=reverse)])
    assert (
        lib.latest_execution_snapshots(tmp_path, date=DAY, symbol="QQQ", limit=20)[-1][
            "sequence_number"
        ]
        == 21
    )


def test_attribution_and_missing_events(tmp_path):
    q = quote(1)
    book(tmp_path, [q])

    def context():
        return lib.liquidityiq_from_artifacts(
            tmp_path, date=DAY, symbols=["QQQ", "SPY"]
        )

    assert not context()["liquidity_buckets"][0]["events_available"]
    assert context()["metadata"]["missing"] == ["SPY"]
    events = [
        dict(stock="QQQ", event_type="add", timestamp_ns=q["timestamp_ns"]),
        dict(stock=None, event_type="cancel", timestamp_ns=q["timestamp_ns"]),
    ]
    store(lib.order_events_parquet_path(tmp_path, DAY, "ALL"), events)
    ctx = context()
    assert ctx["metadata"]["unresolved_event_count"] == 1
    bars = lib.build_liquidity_bars_from_snapshots([q, dict(q, symbol="SPY")], events)
    assert len(bars) == 2
    assert all(x["cancel_count"] == 0 for x in bars)
    assert ctx["liquidity_buckets"][0]["event_count"] == bars[0]["event_count"] == 1


def test_one_sided_is_current(tmp_path):
    q = quote(2)
    for i in range(1, 6):
        q[f"ask_price_{i}_raw"] = q[f"ask_size_{i}"] = None
    book(tmp_path, [quote(1), q])
    ctx = lib.liquidityiq_from_artifacts(tmp_path, date=DAY, symbols=["QQQ"])
    assert ctx["metadata"]["last_two_sided"]["QQQ"]["sequence_number"] == 1
    order = lib.simulate_visible_book_cost(
        ctx["execution_snapshots"][-1], side="buy", order_size=100
    )
    assert order["estimated_unfilled_quantity"] == 100
    assert (
        order["estimated_weighted_avg_price_display"]
        is order["spread_cost_bps"]
        is None
    )


@pytest.mark.parametrize(
    "side,leg,filled", [("buy", "ask", 32000), ("sell", "bid", 34000)]
)
def test_missing_fifth(side, leg, filled):
    q = quote(1)
    q[f"{leg}_price_5_raw"] = float("nan")
    with pytest.raises(ValueError):
        lib.simulate_visible_book_cost(q, side=side, order_size=50000)
    q[f"{leg}_size_5"] = float("nan")
    r = lib.simulate_visible_book_cost(q, side=side, order_size=50000)
    assert r["estimated_fillable_quantity"] == filled
    assert r["estimated_unfilled_quantity"] == 50000 - filled


def test_demo_numbers():
    keys = (
        "avg_spread_1_raw",
        "avg_total_depth_top5",
        "avg_level1_imbalance",
        "two_sided_snapshot_percent",
    )
    for x in DEMO["liquidity_buckets"]:
        assert x["liquidity_score"] == lib.liquidity_score(**{k: x[k] for k in keys})
    assert (
        lib.simulate_visible_book_cost(BOOK, side="buy", order_size=25000)[
            "consumed_levels"
        ][-1]["shares_taken"]
        == 2500
    )
    r = lib.simulate_visible_book_cost(BOOK, side="buy", order_size=50000)
    assert (r["estimated_fillable_quantity"], r["estimated_unfilled_quantity"]) == (
        42500,
        7500,
    )
    assert round(r["estimated_weighted_avg_price_display"], 2) == 213.44
    assert round(r["spread_cost_bps"], 2) == 2.92


def test_evidence_identity(tmp_path):
    path = book(tmp_path, [quote(1)])
    key = dict(symbol="QQQ", dataset="lob_snapshots", date=DAY, run_id="a")
    path.with_name("manifest.json").write_text(
        json.dumps(dict(key, status="success", row_counts={"lob_snapshots": 1}))
    )
    for run, status, expected in [
        ("b", "passed", "Unchecked"),
        ("a", "failed", "Failed"),
        ("a", "passed", "Passed"),
    ]:
        record = dict(
            key,
            run_id=run,
            status=status,
            rules_run=8,
            rules_failed=int(status == "failed"),
            row_count=1,
        )
        path.with_name("validation_report.json").write_text(json.dumps(record))
        assert lib.validation_state(path, DAY, "QQQ", 1) == expected
