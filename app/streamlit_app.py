"""Read-only exploration of five visible levels. No feed access."""

from html import escape
from pathlib import Path
import re

import duckdb
import pandas as pd
import streamlit as st

from itch_data_pipeline.analytics.liquidityiq import (
    liquidityiq_from_artifacts,
    load_liquidityiq_demo,
    simulate_visible_book_cost,
)

st.set_page_config(
    page_title="LiquidityIQ", layout="wide", initial_sidebar_state="collapsed"
)
st.markdown(
    """<style>
.block-container{max-width:1180px;padding-top:3rem;padding-bottom:2rem}
[data-testid="stHeader"]{background:transparent}
[data-testid="stMain"] h1{font-size:2rem;letter-spacing:-.04em;padding-bottom:0}
[data-testid="stMain"] h3{font-size:1.15rem;padding:.1rem 0}
[data-testid="stMainBlockContainer"] [data-testid="stVerticalBlock"]{gap:.65rem}
.iq{display:grid;grid-template-columns:1.18fr 1fr;margin-bottom:10px;gap:14px;font-variant-numeric:tabular-nums}
.iq section{border:1px solid #284055;background:#102131;color:#f2f7fa;border-radius:14px;padding:20px 24px}
.iq header{display:flex;justify-content:space-between;font-size:17px;font-weight:650;align-items:center}
.iq small{letter-spacing:0;font-size:14px;color:#bed0e1;font-weight:400}
.iq table{width:100%;margin:12px 0 0;border:none}
.iq td,.iq th{padding:9px 0!important;text-align:right;border:none!important;border-bottom:1px solid #263d52!important;color:#f1f8ff}
.iq th{font-size:12px;color:#aac0d5;font-weight:500;letter-spacing:.04em}
.iq td:first-child,.iq th:first-child{text-align:left}
.iq i,.iq u{display:block;height:13px;border-radius:3px;background:#324e66}
.iq u{background:#58dec4}
.iq .total{margin-top:16px;font-size:39px;font-weight:660;letter-spacing:-1px;line-height:1.3}
.iq .stats{display:flex;gap:16px;justify-content:space-between;flex-wrap:wrap}
.iq .stats b{font-size:25px;display:block}
.iq .bar{background:repeating-linear-gradient(120deg,#ffbb70,#ffbb70 4px,#553d28 4px,#553d28 8px);margin:14px 0 9px;border-radius:4px}
.iq footer{margin-top:20px;border-top:1px solid #324e66;padding-top:15px}
@media(max-width:760px){.iq{grid-template-columns:1fr}.iq section{padding:14px}.iq .result{grid-row:1}.iq td{font-size:13px}}
</style>""",
    unsafe_allow_html=True,
)


def clock(ns):
    seconds = int(ns) // 1_000_000_000
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"


def fmt(value, suffix=""):
    return "N/A" if pd.isna(value) else f"{value:,.2f}{suffix}"


def display(snap, result):
    levels = result["levels"]
    used = {x["level"]: x["shares_taken"] for x in result["consumed_levels"]}
    maximum = max([x["size"] for x in levels] + [1])
    rows = ""
    for x in levels:
        size = x["size"]
        qty = used.get(x["level"], 0)
        price = f"{x['price_raw'] / 10000:.4f}".rstrip("0")
        whole, _, part = price.partition(".")
        rows += f"""<tr><td>${whole}.{part.ljust(2, "0")}</td><td>{size:,}</td><td>{qty:,}</td>
        <td style="width:38%"><i style="width:{92 * size / maximum}%;margin-left:8%">
        <u style="width:{100 * qty / max(1, size)}%"></u></i></td></tr>"""
    filled = result["estimated_fillable_quantity"]
    left = result["estimated_unfilled_quantity"]
    n = result["requested_shares"]
    pct = 100 * filled / n
    wap = result["estimated_weighted_avg_price_display"]
    cost = fmt(result["spread_cost_bps"], " bps")
    side = "asks" if result["side"] == "buy" else "bids"
    price = f"${wap:,.2f}" if wap is not None else "N/A"
    title = f"{escape(snap['symbol'])} · Visible {side}"
    st.markdown(
        f"""<div class="iq"><section><header>{title}<small>{clock(snap["timestamp_ns"])} feed time</small></header>
<table><thead><tr><th>Price</th><th>Available</th><th>Used</th><th>Used / level</th></tr></thead>
<tbody>{rows or '<tr><td colspan="4">No visible quote</td></tr>'}</tbody></table></section>
<section class="result"><header>Visible coverage</header>
<div class="total">{filled:,} <small>of {n:,} shares</small></div>
<div class="bar"><u style="height:19px;width:{pct}%"></u></div>
<div class="stats"><strong style="color:#65e4cc">{pct:.2f}% covered</strong>
<strong style="color:#ffc477">{left:,} unpriced</strong></div>
<footer class="stats"><div><small>Avg. visible price</small><b>{price}</b></div>
<div><small>Cost vs. midpoint</small><b>{cost}</b></div></footer></section></div>""",
        unsafe_allow_html=True,
    )
    st.caption(
        "Price applies only to covered shares. The book stays fixed. Deeper liquidity and market impact are unknown."
    )
    with st.expander("How the estimate works"):
        st.write(
            "The estimate consumes each displayed level in price order. Divide the total value by covered shares. "
            "Cost is the difference from the midpoint in basis points, reversing the sign for sells."
        )
        st.write(
            "Urgency only changes the heuristic risk thresholds. It has no effect on quantities or price."
        )
        if filled and result["spread_cost_bps"] is not None:
            st.write("Scenario risk", result["risk_label"])
        st.json(result)


with st.sidebar:
    st.header("Data Mode")
    mode = st.selectbox("Mode", ["demo", "local_artifacts"])
    if mode == "local_artifacts":
        output = st.text_input("Output root", "outputs/local")
        date = st.text_input("Date", "2019-12-30")
        symbols = [
            s.strip().upper()
            for s in st.text_input("Symbols", "SPY,QQQ,IWM").split(",")
            if s.strip()
        ]

st.title("LiquidityIQ")
if mode == "demo":
    context = load_liquidityiq_demo()
    st.caption(
        "Synthetic snapshot   /   Five price levels   /   Change data source in the sidebar"
    )
else:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) or not all(
        re.fullmatch(r"[A-Z0-9.-]+", s) for s in symbols
    ):
        st.error("Enter a YYYY-MM-DD date and comma-separated ticker symbols.")
        st.stop()
    try:
        context = liquidityiq_from_artifacts(
            output_root=Path(output), date=date, symbols=symbols
        )
    except (duckdb.Error, OSError, ValueError):
        st.error("Could not read the local partition. Check the files and schema.")
        st.stop()
    st.caption(f"Local snapshots · {date}")
    meta = context["metadata"]
    if meta["missing"]:
        st.warning("No data for " + ", ".join(meta["missing"]))
    st.caption(
        "Book validation · "
        + " / ".join(f"{s} {v}" for s, v in meta["validation"].items())
    )

bars = pd.DataFrame(context["liquidity_buckets"])
if bars.empty:
    st.info("No local observations. Choose demo in the sidebar to use synthetic data.")
    st.stop()
bars["time"] = bars.bucket_start_ns.map(clock)
bars["spread_cents"] = pd.to_numeric(bars.avg_spread_1_raw) / 100
books = {x["symbol"]: x for x in context["execution_snapshots"]}
lab, overview, timeline, quality, evidence = st.tabs(
    [
        "Execution Cost Lab",
        "Executive Overview",
        "Liquidity Timeline",
        "Market Quality",
        "Evidence",
    ]
)
with lab:
    st.subheader("Execution Cost Lab")
    if books:
        a, b, c, d = st.columns([1, 1, 1.7, 1.2])
        sym = a.selectbox("Symbol", sorted(books))
        side = b.selectbox("Side", ["buy", "sell"])
        preset = c.radio(
            "Shares", ["10,000", "25,000", "50,000", "Custom"], index=2, horizontal=True
        )
        amount = (
            int(preset.replace(",", ""))
            if preset != "Custom"
            else c.number_input("Order size", 1, 1_000_000, 75000)
        )
        urgency = d.selectbox(
            "Risk assumption", ["passive", "normal", "aggressive"], index=1
        )
        snap = books[sym]
        if mode != "demo":
            prior = meta["last_two_sided"].get(sym)
            st.caption(
                f"Latest observation · sequence {snap['sequence_number']}"
                + (
                    f" · Previous two-sided quote at {clock(prior['timestamp_ns'])}, sequence {prior['sequence_number']} excluded"
                    if prior
                    else ""
                )
            )
        try:
            display(
                snap,
                simulate_visible_book_cost(
                    snap, side=side, order_size=amount, urgency=urgency
                ),
            )
        except ValueError as exc:
            st.error(str(exc))
    else:
        st.info("No execution snapshots available.")
with overview:
    st.subheader("Executive Overview")
    a, b, c = st.columns(3)
    a.metric("Average liquidity score", fmt(bars.liquidity_score.mean()))
    b.metric("Symbols", bars.symbol.nunique())
    c.metric("Watch or stressed windows", int((bars.stress_regime != "stable").sum()))
    st.dataframe(
        bars.groupby("symbol")[
            [
                "liquidity_score",
                "spread_cents",
                "avg_total_depth_top5",
                "two_sided_snapshot_percent",
            ]
        ].mean()
    )
    st.caption(
        "Heuristic scores combine spread, visible depth, imbalance and two-sided coverage. Higher means more liquid."
    )
with timeline:
    st.subheader("Liquidity Timeline")
    symbol = st.selectbox("Timeline symbol", bars.symbol.value_counts().index.tolist())
    frame = bars[bars.symbol == symbol].sort_values("bucket_start_ns").set_index("time")
    for col, field, title in zip(
        st.columns(3),
        ["spread_cents", "avg_total_depth_top5", "avg_level1_imbalance"],
        ["Spread in cents", "Depth in shares", "Imbalance"],
    ):
        values = pd.to_numeric(frame[field])
        col.metric(title, fmt(values.mean()))
        if values.count() > 1:
            col.line_chart(values)
    st.dataframe(
        frame[
            [
                "spread_cents",
                "avg_total_depth_top5",
                "avg_level1_imbalance",
                "two_sided_snapshot_percent",
                "liquidity_score",
                "stress_regime",
            ]
        ]
    )
with quality:
    st.subheader("Market Quality")
    unknown = context["metadata"].get("unresolved_event_count", 0)
    if unknown is None:
        st.info("Order events unavailable. Activity and ratios cannot be measured.")
    else:
        st.metric("Attributed events", f"{bars.event_count.sum():,}")
        fields = [
            "time",
            "symbol",
            "event_count",
            "add_count",
            "cancel_count",
            "delete_count",
            "execute_count",
            "replace_count",
        ]
        if unknown:
            st.warning(
                f"{unknown:,} events lack a symbol in the source partition. Ratios withheld."
            )
        else:
            ratios = ["cancel_to_add_ratio", "execute_to_add_ratio"]
            for name in ratios:
                bars[name] = pd.to_numeric(bars[name])
            st.caption("Ratios are unavailable where no adds were observed.")
            st.bar_chart(bars.groupby("symbol")[ratios].mean())
            fields += ratios
        st.dataframe(bars[fields], hide_index=True)
with evidence:
    st.subheader("Evidence")
    st.write(
        "The separate SPY run on Iris scanned 29,156,757 feed messages to end of file and saved 614,578 snapshots. "
        "Eight structural checks passed. The synthetic example uses independent data."
    )
    st.markdown(
        "[Read the run report](https://github.com/HetAshar13/itch-data-pipeline/blob/main/reports/final_evidence_report.md)"
    )
    st.json(context["metadata"])
    st.json(context["evidence"])
