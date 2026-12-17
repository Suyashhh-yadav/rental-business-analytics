
import json
from datetime import datetime
from pathlib import Path

import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from html import escape

from src.data_loader import load_data

from src.kpi_calculations import (
    align_weekly_kpis_to_calendar,
    build_week_options,
    calculate_weekly_kpis,
    get_week_comparison,
    format_inr,
)

from src.theme import (
    apply_theme,
    render_kpi_card,
    COLORS,
)


# ============================================================
# 1. PAGE CONFIGURATION
# ============================================================

st.set_page_config(
    page_title="Rental Business Analytics | Weekly Performance",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

apply_theme()


# ============================================================
# 2. LOAD DATA
# ============================================================

try:

    customers, rentals, payments = load_data()

    # Use the same declared source-coverage contract as the scheduled pipeline.
    coverage_path = Path(__file__).resolve().parent / "ops" / "source_coverage.json"
    if not coverage_path.is_file():
        raise FileNotFoundError(
            f"Source coverage file not found: {coverage_path}"
        )

    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    required_watermarks = (
        "rentals_complete_through",
        "payments_complete_through",
    )
    if not isinstance(coverage, dict):
        raise ValueError("ops/source_coverage.json must contain a JSON object.")

    missing_watermarks = [
        key for key in required_watermarks if key not in coverage
    ]
    if missing_watermarks:
        raise ValueError(
            f"Missing source coverage fields: {missing_watermarks}"
        )

    for field in required_watermarks:
        value = coverage[field]
        if not isinstance(value, str):
            raise ValueError(f"{field} must use YYYY-MM-DD format.")
        try:
            parsed = datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError(f"{field} must use YYYY-MM-DD format.") from exc
        if parsed.isoformat() != value:
            raise ValueError(f"{field} must use YYYY-MM-DD format.")

    weekly_observed = calculate_weekly_kpis(
        rentals,
        payments,
    )

    week_options = build_week_options(
        rentals,
        payments,
        rentals_complete_through=coverage["rentals_complete_through"],
        payments_complete_through=coverage["payments_complete_through"],
    )
    weekly = align_weekly_kpis_to_calendar(weekly_observed, week_options)

except Exception as exc:

    st.error(f"Could not load source data: {exc}")

    st.info(
        "Check customers.txt, rentals.txt and payments.txt in data/, "
        "and ops/source_coverage.json."
    )

    st.stop()


if not week_options:

    st.error(
        "No complete Monday–Sunday reporting weeks available."
    )

    st.stop()


# ============================================================
# 3. SIDEBAR NAVIGATION
# ============================================================

with st.sidebar:

    # SECTION 1: BRAND

    with st.container(border=True):

        st.markdown("## Rental Business Analytics")

        st.caption("WEEKLY ANALYTICS")


    # SECTION 2: WORKSPACE

    with st.container(border=True):

        st.markdown("**WORKSPACE**")

        st.page_link(
            "app.py",
            label="Weekly overview",
            icon="📊",
        )

        st.page_link(
            "pages/2_Retention_Analysis.py",
            label="Retention analysis",
            icon="👥",
        )

        st.caption(
            "Operational performance and customer retention."
        )


    # SECTION 3: REPORTING PERIOD

    with st.container(border=True):

        st.markdown("**REPORTING PERIOD**")

        week_labels = [
            item["label"]
            for item in week_options
        ]

        selected_label = st.selectbox(
            "Select reporting week",
            options=week_labels,
            index=len(week_labels) - 1,
            label_visibility="collapsed",
        )

        selected_week = next(
            item
            for item in week_options
            if item["label"] == selected_label
        )


    # SECTION 4: DATA SOURCES

    with st.container(border=True):

        st.markdown("**DATA SOURCES**")

        st.caption(
            f"{len(customers):,} customers · {len(rentals):,} rentals · "
            f"{len(payments):,} payment records"
        )
        st.caption(
            f"Latest rental start: {rentals['start_date'].max():%d %b %Y}"
        )
        st.caption(
            f"Latest payment: {payments['payment_date'].max():%d %b %Y}"
        )
        st.caption(
            "Declared source coverage: "
            f"rentals through {coverage['rentals_complete_through']} · "
            f"payments through {coverage['payments_complete_through']}"
        )
        st.caption("Coverage dates are the reporting boundary; latest event dates are observed file maxima.")


# ============================================================
# 4. CURRENT WEEK VS PREVIOUS WEEK
# ============================================================

current, previous = get_week_comparison(
    weekly,
    selected_week["week_start"],
)

if current is None or previous is None:

    st.error(
        "The selected week or its preceding week is unavailable."
    )

    st.stop()


# ============================================================
# 5. DASHBOARD HEADER
# ============================================================

st.markdown(
    '<div class="eyebrow">OPERATIONS INTELLIGENCE</div>',
    unsafe_allow_html=True,
)

st.markdown(
    '<h1 class="page-title">Weekly performance</h1>',
    unsafe_allow_html=True,
)

st.markdown(
    '<div class="page-subtitle">'
    'Rental acquisition and payment health at a glance.'
    '</div>',
    unsafe_allow_html=True,
)

previous_week_end = (
    previous["week_start"]
    + pd.Timedelta(days=6)
)

st.caption(
    f"Reporting week: "
    f"{selected_week['week_start']:%d %b} – "
    f"{selected_week['week_end']:%d %b %Y}"
    f"  ·  Compared with: "
    f"{previous['week_start']:%d %b} – "
    f"{previous_week_end:%d %b %Y}"
)


# ============================================================
# 6. SELECTED-WEEK METRICS AND REVENUE ATTRIBUTION
# ============================================================

selected_week_start = pd.Timestamp(selected_week["week_start"]).normalize()
selected_week_end = selected_week_start + pd.Timedelta(days=7)

# Filter payment events by payment_date, then attribute successful collections
# to the rental's category and the customer's city. Source frames are untouched.
selected_payments = payments.loc[
    (payments["payment_date"] >= selected_week_start)
    & (payments["payment_date"] < selected_week_end)
].copy()

successful_payments = selected_payments.loc[
    selected_payments["status_clean"].eq("success")
].copy()

rental_dimensions = rentals[
    ["rental_id", "customer_id", "product_category", "start_date"]
].copy()
customer_dimensions = customers[["customer_id", "city", "channel"]].copy()

# Normalize join keys only on dashboard-local copies.
for frame in (rental_dimensions, customer_dimensions):
    frame["customer_id"] = frame["customer_id"].astype("string").str.strip()
rental_dimensions["rental_id"] = (
    rental_dimensions["rental_id"].astype("string").str.strip()
)
successful_payments["rental_id"] = (
    successful_payments["rental_id"].astype("string").str.strip()
)

if rental_dimensions["rental_id"].duplicated().any():
    st.error("Rental IDs are not unique. Revenue attribution cannot be calculated reliably.")
    st.stop()
if customer_dimensions["customer_id"].duplicated().any():
    st.error("Customer IDs are not unique. Revenue attribution cannot be calculated reliably.")
    st.stop()

rental_dimensions["product_category"] = (
    rental_dimensions["product_category"].fillna("Unknown").astype("string").str.strip()
    .replace("", "Unknown")
)
customer_dimensions["city"] = (
    customer_dimensions["city"].fillna("Unknown").astype("string").str.strip()
    .replace("", "Unknown")
)
customer_dimensions["channel"] = (
    customer_dimensions["channel"].fillna("Unknown").astype("string").str.strip()
    .replace("", "Unknown")
)
rental_dimensions["start_date"] = pd.to_datetime(
    rental_dimensions["start_date"], errors="coerce"
)

revenue_attribution = successful_payments.merge(
    rental_dimensions,
    on="rental_id",
    how="left",
    validate="many_to_one",
).merge(
    customer_dimensions,
    on="customer_id",
    how="left",
    validate="many_to_one",
)

revenue_attribution["product_category"] = (
    revenue_attribution["product_category"].fillna("Unknown")
)
revenue_attribution["city"] = revenue_attribution["city"].fillna("Unknown")

category_revenue = (
    revenue_attribution.groupby("product_category", dropna=False)["amount"]
    .sum().sort_values(ascending=False)
)
city_revenue = (
    revenue_attribution.groupby("city", dropna=False)["amount"]
    .sum().sort_values(ascending=False)
)

if not category_revenue.empty:
    top_category_name = str(category_revenue.index[0])
    top_category_amount = float(category_revenue.iloc[0])
else:
    top_category_name, top_category_amount = "No collections", None

if not city_revenue.empty:
    top_city_name = str(city_revenue.index[0])
    top_city_amount = float(city_revenue.iloc[0])
else:
    top_city_name, top_city_amount = "No collections", None

failed_payments = selected_payments.loc[
    selected_payments["status_clean"].eq("failed")
]
failed_count = len(failed_payments)
failed_value = float(failed_payments["amount"].sum())
total_attempts = len(selected_payments)
successful_attempts = len(successful_payments)


# ============================================================
# 7. EIGHT HEADLINE KPI CARDS
# ============================================================

rental_now = current["new_rental_starts"]
rental_previous = previous["new_rental_starts"]
rental_change = rental_now - rental_previous
rental_pct = (
    rental_change / abs(rental_previous) * 100
    if rental_previous != 0 else None
)
rental_delta = f"{rental_change:+,} vs previous week"
if rental_pct is not None:
    rental_delta += f" ({rental_pct:+.1f}%)"

collections_now = current["successful_collections"]
collections_previous = previous["successful_collections"]
collections_change = collections_now - collections_previous
collections_pct = (
    collections_change / abs(collections_previous) * 100
    if collections_previous != 0 else None
)
collections_delta = f"{format_inr(collections_change)} vs previous week"
if collections_pct is not None:
    collections_delta += f" ({collections_pct:+.1f}%)"

success_now = current["payment_success_rate"]
success_previous = previous["payment_success_rate"]
has_current_rate = pd.notna(success_now)
has_comparison_rate = pd.notna(success_previous)
success_change = (
    success_now - success_previous
    if has_current_rate and has_comparison_rate else float("nan")
)

kpi_rows = [st.columns(4, gap="medium"), st.columns(4, gap="medium")]

kpi_specs = [
    {
        "label": "New rental starts",
        "value": f"{rental_now:,}",
        "delta": rental_delta,
        "positive": rental_change >= 0,
    },
    {
        "label": "Successful collections",
        "value": format_inr(collections_now),
        "delta": collections_delta,
        "positive": collections_change >= 0,
    },
    {
        "label": "Payment success rate",
        "value": f"{success_now:.1f}%" if has_current_rate else "N/A",
        "delta": (
            f"{success_change:+.1f} pp vs previous week"
            if pd.notna(success_change)
            else "Insufficient payment attempts for comparison"
        ),
        "positive": bool(success_change >= 0) if pd.notna(success_change) else None,
    },
    {
        "label": "Failed payment attempts",
        "value": f"{failed_count:,}",
        "delta": "Selected reporting week",
        "positive": False if failed_count else None,
    },
    {
        "label": "Gross failed-payment value",
        "value": format_inr(failed_value),
        "delta": "Selected reporting week",
        "positive": False if failed_value else None,
    },
    {
        "label": "Payment attempts",
        "value": f"{total_attempts:,}",
        "delta": f"{successful_attempts:,} successful attempts",
        "positive": None,
    },
    {
        "label": "Top category collections",
        "value": format_inr(top_category_amount) if top_category_amount is not None else "N/A",
        "delta": top_category_name,
        "positive": None,
    },
    {
        "label": "Top city collections",
        "value": format_inr(top_city_amount) if top_city_amount is not None else "N/A",
        "delta": top_city_name,
        "positive": None,
    },
]

for index, spec in enumerate(kpi_specs):
    row_index, column_index = divmod(index, 4)
    with kpi_rows[row_index][column_index]:
        render_kpi_card(**spec)

st.markdown(
    '<div class="context-note">'
    '<b>Payment risk:</b> Gross failed-payment value is the value of failed '
    'attempts, not confirmed lost revenue. Some failed transactions may be '
    'followed by later successful payments.'
    '</div>',
    unsafe_allow_html=True,
)


# ============================================================
# 8. KPI INTERPRETATION
# ============================================================

st.markdown(
    '<div class="context-note">'
    '<b>Interpretation:</b> Rental starts use rental start dates; '
    'collections and payment success use payment dates. '
    'These are different event populations, so read them together '
    'rather than treating collections as a direct measure of new demand.'
    '</div>',
    unsafe_allow_html=True,
)


# ============================================================
# 8. PREPARE WEEKLY CHART DATA
# ============================================================

# Selected week plus up to 15 preceding weeks.

chart_start = (
    selected_week["week_start"]
    - pd.Timedelta(days=7 * 15)
)

chart_end = selected_week["week_start"]

chart_df = weekly.loc[
    (weekly.index >= chart_start)
    & (weekly.index <= chart_end)
].copy()


# Continuous weekly index: missing weeks remain gaps.

chart_df = chart_df.reindex(
    pd.date_range(
        start=chart_start,
        end=chart_end,
        freq="7D",
    )
)

chart_df.index.name = "week_start"

chart_df["week_label"] = [
    date.strftime("%d %b")
    for date in chart_df.index
]


# ============================================================
# 9. SELECTED-WEEK REVENUE BREAKDOWN
# ============================================================

st.markdown("")
st.markdown(
    '<div class="section-title">2. Selected-week collections breakdown</div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="section-caption">Successful payment collections attributed to rental category and customer city</div>',
    unsafe_allow_html=True,
)

revenue_col1, revenue_col2 = st.columns(2, gap="large")


def build_revenue_bar(values, bar_color, left_margin):
    """Create a compact, ranked horizontal revenue chart in the app theme."""
    ranked = values.sort_values(ascending=True)
    labels = ranked.index.astype(str).tolist()
    amounts = ranked.astype(float).tolist()
    total = float(sum(amounts))
    chart_height = 430

    figure = go.Figure(
        go.Bar(
            x=amounts,
            y=labels,
            orientation="h",
            marker={"color": bar_color, "line": {"width": 0}},
            text=[format_inr(value) for value in amounts],
            textposition="outside",
            cliponaxis=False,
            hovertemplate=(
                "%{y}<br>Successful collections: ₹%{x:,.0f}"
                "<extra></extra>"
            ),
        )
    )
    figure.update_layout(
        template="plotly_white",
        paper_bgcolor=COLORS["surface"],
        plot_bgcolor=COLORS["surface"],
        font={"family": "Arial", "color": COLORS["text"], "size": 12},
        height=chart_height,
        margin={"l": left_margin, "r": 78, "t": 18, "b": 38},
        showlegend=False,
        bargap=0.38,
        xaxis={
            "title": None,
            "showgrid": True,
            "gridcolor": COLORS["grid"],
            "zeroline": False,
            "showline": False,
            "ticks": "",
            "showticklabels": False,
            "rangemode": "tozero",
        },
        yaxis={
            "title": None,
            "showgrid": False,
            "showline": False,
            "ticks": "",
            "tickfont": {"color": COLORS["text"], "size": 12},
            "automargin": True,
        },
        hoverlabel={"bgcolor": COLORS["surface"], "font": {"color": COLORS["text"]}},
    )
    return figure, total


with revenue_col1:
    st.markdown("**Collections by product category**")
    if category_revenue.empty:
        st.info("No successful collections for the selected week.")
    else:
        category_fig, category_total = build_revenue_bar(
            category_revenue, COLORS["blue"], 130
        )
        st.plotly_chart(
            category_fig,
            use_container_width=True,
            config={"displayModeBar": False, "responsive": True},
        )
        st.caption(f"Total category collections · {format_inr(category_total)}")

with revenue_col2:
    st.markdown("**Collections by city**")
    if city_revenue.empty:
        st.info("No successful collections for the selected week.")
    else:
        city_fig, city_total = build_revenue_bar(
            city_revenue, COLORS["green"], 130
        )
        st.plotly_chart(
            city_fig,
            use_container_width=True,
            config={"displayModeBar": False, "responsive": True},
        )
        st.caption(f"Total city collections · {format_inr(city_total)}")

st.caption(
    f"Successful payments collected from {selected_week_start:%d %b %Y} "
    f"to {(selected_week_end - pd.Timedelta(days=1)):%d %b %Y}. "
    "Revenue is grouped by payment date and attributed to the rental's category and customer city."
)


# ============================================================
# 10. CATEGORY AND CITY MOMENTUM
# ============================================================

st.markdown("")
st.markdown(
    '<div class="section-title">Category & city momentum</div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="section-caption">'
    'Change in distinct rental starts: latest 4 weeks vs preceding 4 weeks'
    '</div>',
    unsafe_allow_html=True,
)

# Attribute each rental start to the customer's recorded city and
# acquisition channel. All operations use dashboard-local copies.
demand_rentals = rental_dimensions.merge(
    customer_dimensions,
    on="customer_id",
    how="left",
    validate="many_to_one",
)
demand_rentals["city"] = demand_rentals["city"].fillna("Unknown")
demand_rentals["channel"] = demand_rentals["channel"].fillna("Unknown")
demand_rentals["product_category"] = (
    demand_rentals["product_category"].fillna("Unknown")
)
demand_rentals["week_start"] = (
    demand_rentals["start_date"].dt.to_period("W-SUN").dt.start_time
)

# Compare two four-week blocks ending at the selected reporting week.
# This reduces week-to-week noise in low-volume category and city segments.
latest_period_start = selected_week_start - pd.Timedelta(days=21)
previous_period_start = selected_week_start - pd.Timedelta(days=49)
demand_comparison = demand_rentals.loc[
    (demand_rentals["week_start"] >= previous_period_start)
    & (demand_rentals["week_start"] <= selected_week_start)
].copy()
demand_comparison["comparison_period"] = demand_comparison["week_start"].apply(
    lambda date: (
        "Latest 4 weeks"
        if date >= latest_period_start
        else "Previous 4 weeks"
    )
)


def summarize_segment_momentum(frame, segment_column):
    """Return comparable four-week rental-start counts and movement."""
    if frame.empty:
        return pd.DataFrame(
            columns=["Previous 4 weeks", "Latest 4 weeks", "Change", "Change %"]
        )

    counts = (
        frame.groupby([segment_column, "comparison_period"])["rental_id"]
        .nunique()
        .unstack("comparison_period", fill_value=0)
        .reindex(
            columns=["Previous 4 weeks", "Latest 4 weeks"],
            fill_value=0,
        )
    )
    counts.columns = ["Previous 4 weeks", "Latest 4 weeks"]
    counts["Change"] = counts["Latest 4 weeks"] - counts["Previous 4 weeks"]
    counts["Change %"] = counts.apply(
        lambda row: (
            (row["Change"] / row["Previous 4 weeks"] * 100)
            if row["Previous 4 weeks"] > 0 else float("nan")
        ),
        axis=1,
    )
    return counts.sort_values("Change", ascending=True)


def build_weekly_delta_chart(counts):
    """Show absolute rental-start movement; percentage is available on hover."""
    if counts.empty:
        return None

    labels = counts.index.astype(str).tolist()
    changes = counts["Change"].astype(int).tolist()
    percent_labels = counts["Change %"].map(
        lambda value: f"{value:+.1f}%" if pd.notna(value) else "N/A (zero baseline)"
    ).tolist()
    customdata = list(zip(
        counts["Previous 4 weeks"].tolist(),
        counts["Latest 4 weeks"].tolist(),
        percent_labels,
    ))
    colors = [
        COLORS["green"] if value > 0
        else COLORS["red"] if value < 0
        else "#A7AFB8"
        for value in changes
    ]
    max_abs = max([abs(value) for value in changes] + [1])
    padding = max(0.8, max_abs * 0.22)

    figure = go.Figure(
        go.Bar(
            x=changes,
            y=labels,
            orientation="h",
            marker={"color": colors, "line": {"width": 0}},
            text=[f"{value:+,}" for value in changes],
            textposition="outside",
            cliponaxis=False,
            customdata=customdata,
            hovertemplate=(
                "%{y}<br>"
                "Change: %{x:+,} rentals<br>"
                "Previous 4 weeks: %{customdata[0]:,.0f}<br>"
                "Latest 4 weeks: %{customdata[1]:,.0f}<br>"
                "Change: %{customdata[2]}"
                "<extra></extra>"
            ),
        )
    )
    figure.update_layout(
        template="plotly_white",
        paper_bgcolor=COLORS["surface"],
        plot_bgcolor=COLORS["surface"],
        font={"family": "Arial", "color": COLORS["text"], "size": 12},
        height=390,
        margin={"l": 125, "r": 42, "t": 18, "b": 28},
        showlegend=False,
        xaxis={
            "title": "Change in rental starts",
            "range": [-max_abs - padding, max_abs + padding],
            "zeroline": True,
            "zerolinecolor": "#89939E",
            "zerolinewidth": 1,
            "gridcolor": COLORS["grid"],
            "tickfont": {"color": COLORS["text"], "size": 11},
        },
        yaxis={
            "title": None,
            "showgrid": False,
            "ticks": "",
            "tickfont": {"color": COLORS["text"], "size": 11},
            "automargin": True,
        },
        hoverlabel={
            "bgcolor": COLORS["surface"],
            "font": {"color": COLORS["text"]},
        },
    )
    return figure


category_momentum_data = summarize_segment_momentum(
    demand_comparison, "product_category"
)
city_momentum_data = summarize_segment_momentum(
    demand_comparison, "city"
)

momentum_col1, momentum_col2 = st.columns(2, gap="large")

with momentum_col1:
    st.markdown("**Rental starts by product category**")
    category_momentum = build_weekly_delta_chart(category_momentum_data)
    if category_momentum is None:
        st.info("No category-level rental starts for these weeks.")
    else:
        st.plotly_chart(
            category_momentum,
            use_container_width=True,
            config={"displayModeBar": False, "responsive": True},
        )

with momentum_col2:
    st.markdown("**Rental starts by city**")
    city_momentum = build_weekly_delta_chart(city_momentum_data)
    if city_momentum is None:
        st.info("No city-level rental starts for these weeks.")
    else:
        st.plotly_chart(
            city_momentum,
            use_container_width=True,
            config={"displayModeBar": False, "responsive": True},
        )

st.caption(
    f"Comparing {previous_period_start:%d %b}–"
    f"{(latest_period_start - pd.Timedelta(days=1)):%d %b} with "
    f"{latest_period_start:%d %b}–"
    f"{(selected_week_start + pd.Timedelta(days=6)):%d %b %Y}. "
    "Positive values indicate growth; negative values indicate decline. "
    "Bars show absolute change; hover shows percentage change when a prior-period baseline exists. "
    "Interpret small segment counts cautiously."
)


# ============================================================
# 11. ACQUISITION CHANNEL PERFORMANCE
# ============================================================

st.markdown("")
st.markdown(
    '<div class="section-title">Acquisition channel performance</div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="section-caption">'
    'Weekly rental starts attributed to each customer’s recorded acquisition channel'
    '</div>',
    unsafe_allow_html=True,
)

channel_window = demand_rentals.loc[
    (demand_rentals["week_start"] >= chart_start)
    & (demand_rentals["week_start"] <= chart_end)
].copy()

channel_weeks = chart_df.index
channel_counts = (
    channel_window.groupby(["week_start", "channel"])["rental_id"]
    .nunique()
    .unstack("channel")
    .reindex(channel_weeks)
)

if channel_counts.empty or channel_counts.shape[1] == 0:
    st.info("No acquisition-channel rental data is available for this period.")
else:
    channel_counts = channel_counts.loc[
        :, channel_counts.sum(axis=0).sort_values(ascending=False).index
    ]

    channel_palette = [
        COLORS["blue"],
        COLORS["green"],
        "#8FA5BF",
        "#C39A62",
        COLORS["red"],
        "#7E8A96",
    ]
    channel_chart = go.Figure()

    for index, channel_name in enumerate(channel_counts.columns):
        channel_color = channel_palette[index % len(channel_palette)]
        channel_chart.add_trace(
            go.Scatter(
                x=[date.strftime("%d %b") for date in channel_counts.index],
                y=channel_counts[channel_name],
                name=str(channel_name),
                mode="lines",
                stackgroup="channels",
                line={"width": 1.2, "color": channel_color},
                hovertemplate=(
                    "%{x}<br>"
                    f"{channel_name}: " + "%{y:,.0f} rental starts"
                    "<extra></extra>"
                ),
            )
        )

    channel_chart.update_layout(
        template="plotly_white",
        paper_bgcolor=COLORS["surface"],
        plot_bgcolor=COLORS["surface"],
        font={"family": "Arial", "color": COLORS["text"], "size": 12},
        height=340,
        margin={"l": 48, "r": 20, "t": 48, "b": 42},
        hovermode="x unified",
        legend={
            "orientation": "h",
            "y": 1.14,
            "x": 0,
            "font": {"color": COLORS["text"], "size": 11},
        },
        xaxis={
            "title": None,
            "showgrid": False,
            "tickangle": 0,
            "tickfont": {"color": COLORS["text"], "size": 10},
        },
        yaxis={
            "title": "Distinct rental starts",
            "rangemode": "tozero",
            "gridcolor": COLORS["grid"],
            "zeroline": False,
            "tickfont": {"color": COLORS["text"], "size": 11},
            "title_font": {"color": COLORS["text"], "size": 12},
        },
    )
    st.plotly_chart(
        channel_chart,
        use_container_width=True,
        config={"displayModeBar": False, "responsive": True},
    )

st.caption(
    "Channel performance measures rental-start volume by the customer’s recorded "
    "acquisition channel. Marketing spend, impressions and lead data are not in "
    "the supplied source tables, so this view does not measure CAC or channel ROI. "
    "Missing weeks are left blank rather than presented as confirmed zero demand."
)


# ============================================================
# 12. RENTAL-START TREND
# ============================================================

st.markdown("")
st.markdown(
    '<div class="section-title">Rental-start trend</div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="section-caption">'
    'Weekly distinct rental starts across the selected week and 15 preceding weeks'
    '</div>',
    unsafe_allow_html=True,
)

rental_chart = go.Figure()
rental_bar_colors = [
    COLORS["blue"] if week == selected_week_start else "#DCE5EF"
    for week in chart_df.index
]

rental_chart.add_trace(
    go.Bar(
        x=chart_df["week_label"],
        y=chart_df["new_rental_starts"],
        name="Rental starts",
        marker={"color": rental_bar_colors, "line": {"width": 0}},
        hovertemplate=(
            "%{x}<br>Rental starts: %{y:,.0f}"
            "<extra></extra>"
        ),
    )
)

rental_chart.add_trace(
    go.Scatter(
        x=chart_df["week_label"],
        y=chart_df["new_rental_starts"].rolling(
            window=4,
            min_periods=4,
        ).mean(),
        name="4-week average",
        mode="lines",
        line={"color": COLORS["green"], "width": 2.8},
        hovertemplate=(
            "%{x}<br>4-week average: %{y:.1f}"
            "<extra></extra>"
        ),
    )
)

rental_tick_labels = chart_df["week_label"].tolist()
rental_tick_values = rental_tick_labels[::2]
if rental_tick_labels and rental_tick_labels[-1] not in rental_tick_values:
    rental_tick_values.append(rental_tick_labels[-1])

rental_chart.update_layout(
    template="plotly_white",
    paper_bgcolor=COLORS["surface"],
    plot_bgcolor=COLORS["surface"],
    font={"family": "Arial", "color": COLORS["text"], "size": 12},
    height=330,
    margin={"l": 48, "r": 22, "t": 48, "b": 42},
    legend={
        "orientation": "h",
        "y": 1.14,
        "x": 0,
        "font": {"color": COLORS["text"], "size": 11},
    },
    xaxis={
        "title": None,
        "showgrid": False,
        "tickangle": 0,
        "tickmode": "array",
        "tickvals": rental_tick_values,
        "tickfont": {"color": COLORS["text"], "size": 10},
    },
    yaxis={
        "title": "Distinct rental starts",
        "rangemode": "tozero",
        "gridcolor": COLORS["grid"],
        "zeroline": False,
        "tickfont": {"color": COLORS["text"], "size": 11},
        "title_font": {"color": COLORS["text"], "size": 12},
    },
    hovermode="x unified",
)
st.plotly_chart(
    rental_chart,
    use_container_width=True,
    config={"displayModeBar": False, "responsive": True},
)


# ============================================================
# 13. PAYMENT HEALTH
# ============================================================

st.markdown("")
st.markdown(
    '<div class="section-title">Payment health</div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="section-caption">'
    'Payment attempt volume and success rate · counts show operational scale; '
    'the line shows reliability'
    '</div>',
    unsafe_allow_html=True,
)

payment_attempts = chart_df["payment_attempts"].astype(float)
successful_attempts = chart_df["successful_attempts"].astype(float)
failed_attempts = (payment_attempts - successful_attempts).clip(lower=0)
payment_week_labels = chart_df["week_label"].tolist()
payment_customdata = list(zip(
    successful_attempts.where(payment_attempts.notna()).tolist(),
    failed_attempts.where(payment_attempts.notna()).tolist(),
))

payment_chart = go.Figure()
payment_chart.add_trace(
    go.Bar(
        x=payment_week_labels,
        y=successful_attempts.where(payment_attempts.notna()),
        name="Successful attempts",
        marker_color=COLORS["green"],
        customdata=payment_customdata,
        hovertemplate=(
            "%{x}<br>Successful attempts: %{y:,.0f}<br>"
            "Failed attempts: %{customdata[1]:,.0f}"
            "<extra></extra>"
        ),
    )
)
payment_chart.add_trace(
    go.Bar(
        x=payment_week_labels,
        y=failed_attempts.where(payment_attempts.notna()),
        name="Failed attempts",
        marker_color=COLORS["red"],
        customdata=payment_customdata,
        hovertemplate=(
            "%{x}<br>Failed attempts: %{y:,.0f}<br>"
            "Successful attempts: %{customdata[0]:,.0f}"
            "<extra></extra>"
        ),
    )
)
payment_chart.add_trace(
    go.Scatter(
        x=payment_week_labels,
        y=chart_df["payment_success_rate"],
        name="Payment success rate",
        mode="lines+markers",
        yaxis="y2",
        line={"color": COLORS["blue"], "width": 2.8},
        marker={"size": 7, "color": COLORS["blue"]},
        connectgaps=False,
        hovertemplate=(
            "%{x}<br>Payment success rate: %{y:.1f}%"
            "<extra></extra>"
        ),
    )
)

payment_chart.update_layout(
    template="plotly_white",
    paper_bgcolor=COLORS["surface"],
    plot_bgcolor=COLORS["surface"],
    font={"family": "Arial", "color": COLORS["text"], "size": 12},
    height=350,
    margin={"l": 48, "r": 58, "t": 48, "b": 42},
    barmode="stack",
    bargap=0.28,
    hovermode="x unified",
    legend={
        "orientation": "h",
        "y": 1.14,
        "x": 0,
        "font": {"color": COLORS["text"], "size": 11},
    },
    xaxis={
        "title": None,
        "showgrid": False,
        "tickangle": 0,
        "tickmode": "array",
        "tickvals": rental_tick_values,
        "tickfont": {"color": COLORS["text"], "size": 10},
    },
    yaxis={
        "title": "Payment attempts",
        "rangemode": "tozero",
        "gridcolor": COLORS["grid"],
        "zeroline": False,
        "tickfont": {"color": COLORS["text"], "size": 11},
        "title_font": {"color": COLORS["text"], "size": 12},
    },
    yaxis2={
        "title": "Success rate",
        "overlaying": "y",
        "side": "right",
        "range": [0, 105],
        "ticksuffix": "%",
        "showgrid": False,
        "tickfont": {"color": COLORS["blue"], "size": 10},
        "title_font": {"color": COLORS["blue"], "size": 11},
    },
)
st.plotly_chart(
    payment_chart,
    use_container_width=True,
    config={"displayModeBar": False, "responsive": True},
)

st.caption(
    "Bars show successful and failed transaction counts; the blue line shows "
    "success rate. Weeks without payment records remain blank rather than "
    "being interpreted as confirmed zero activity."
)


# ============================================================
# 14. MANAGEMENT READOUT — VISUAL, DATA-DRIVEN SUMMARY
# ============================================================

st.markdown("")
st.markdown(
    '<div class="section-title">Management readout</div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="section-caption">'
    'The signals that matter this week — and where management should look next'
    '</div>',
    unsafe_allow_html=True,
)

# Keep styling local to this section so the rest of the dashboard theme
# and other pages remain unchanged.
st.markdown(
    """
    <style>
    .mgmt-grid {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 14px;
        margin: 8px 0 14px;
    }
    .mgmt-card {
        --accent: #4779A8;
        --tint: #EEF3F8;
        background: #FFFFFF;
        border: 1px solid #DADADA;
        border-top: 3px solid var(--accent);
        border-radius: 12px;
        padding: 17px 18px 18px;
        min-height: 178px;
        box-shadow: 0 2px 8px rgba(37, 37, 37, .045);
        transition: transform .16s ease, box-shadow .16s ease;
        box-sizing: border-box;
    }
    .mgmt-card:hover {
        transform: translateY(-2px);
        box-shadow: 0 7px 18px rgba(37, 37, 37, .08);
    }
    .mgmt-card-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        margin-bottom: 15px;
    }
    .mgmt-heading {
        display: flex;
        align-items: center;
        gap: 10px;
        color: #252525;
        font-size: 15px;
        font-weight: 700;
        line-height: 1.25;
    }
    .mgmt-icon {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 34px;
        height: 34px;
        border-radius: 9px;
        background: var(--tint);
        color: var(--accent);
        font-size: 17px;
        font-weight: 700;
        flex: 0 0 34px;
    }
    .mgmt-status {
        display: inline-flex;
        align-items: center;
        border-radius: 999px;
        padding: 5px 9px;
        background: var(--tint);
        color: var(--accent);
        font-size: 10px;
        font-weight: 750;
        letter-spacing: .045em;
        text-transform: uppercase;
        white-space: nowrap;
    }
    .mgmt-body {
        color: #41464D;
        font-size: 14px;
        line-height: 1.62;
        margin: 0;
    }
    .mgmt-meta {
        color: #777F88;
        font-size: 10px;
        font-weight: 700;
        letter-spacing: .075em;
        text-transform: uppercase;
        margin-top: 13px;
    }
    .mgmt-movement-grid {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 14px;
        margin: 0 0 10px;
    }
    .mgmt-movement-card {
        background: #FFFFFF;
        border: 1px solid #DADADA;
        border-radius: 12px;
        padding: 17px 18px;
        box-shadow: 0 2px 8px rgba(37, 37, 37, .04);
        box-sizing: border-box;
    }
    .mgmt-movement-title {
        color: #252525;
        font-size: 14px;
        font-weight: 750;
        margin-bottom: 4px;
    }
    .mgmt-movement-subtitle {
        color: #777F88;
        font-size: 11px;
        margin-bottom: 14px;
    }
    .mgmt-movement-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        padding: 10px 0;
        border-top: 1px solid #EEF0F2;
    }
    .mgmt-movement-row:first-of-type {
        border-top: 0;
    }
    .mgmt-movement-label {
        color: #68717B;
        font-size: 11px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: .045em;
        min-width: 92px;
    }
    .mgmt-movement-name {
        color: #252525;
        font-size: 13px;
        font-weight: 650;
        flex: 1;
        text-align: left;
    }
    .mgmt-change {
        border-radius: 7px;
        padding: 5px 8px;
        font-size: 12px;
        font-weight: 750;
        white-space: nowrap;
    }
    .mgmt-change.up {
        color: #286A55;
        background: #EAF3EF;
    }
    .mgmt-change.down {
        color: #A52A2F;
        background: #F9ECEC;
    }
    .mgmt-change.neutral {
        color: #68717B;
        background: #F0F2F4;
    }
    .mgmt-footnote {
        color: #777F88;
        font-size: 11px;
        line-height: 1.55;
        padding: 9px 12px;
        background: #F7F8F9;
        border: 1px solid #E7E9EC;
        border-radius: 8px;
        margin-top: 8px;
    }
    @media (max-width: 900px) {
        .mgmt-grid { grid-template-columns: 1fr; }
        .mgmt-movement-grid { grid-template-columns: 1fr; }
        .mgmt-card { min-height: 0; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def _status_style(status, kind):
    """Return restrained theme colors for the current management signal."""
    if kind == "demand":
        if status == "Growth":
            return "#3F806B", "#EAF3EF", "↗"
        if status == "Decline":
            return "#B51218", "#F9ECEC", "↘"
        return "#4779A8", "#EEF3F8", "•"
    if kind == "collections":
        if status == "Up":
            return "#3F806B", "#EAF3EF", "↗"
        if status == "Down":
            return "#B51218", "#F9ECEC", "↘"
        return "#4779A8", "#EEF3F8", "•"
    if status == "Needs attention":
        return "#B51218", "#F9ECEC", "!"
    if status == "Improved":
        return "#3F806B", "#EAF3EF", "✓"
    return "#4779A8", "#EEF3F8", "i"


def _render_signal_card(title, status, body, kind, meta):
    accent, tint, symbol = _status_style(status, kind)
    return (
        '<div class="mgmt-card" style="--accent:' + accent
        + ';--tint:' + tint + ';">'
        '<div class="mgmt-card-head">'
        '<div class="mgmt-heading"><span class="mgmt-icon">' + symbol
        + '</span>' + escape(title) + '</div>'
        '<span class="mgmt-status">' + escape(status) + '</span>'
        '</div>'
        '<p class="mgmt-body">' + escape(body) + '</p>'
        '<div class="mgmt-meta">' + escape(meta) + '</div>'
        '</div>'
    )


# Demand movement.
if rental_previous > 0:
    demand_change_pct = rental_change / rental_previous * 100
    demand_text = (
        f"Rental starts {'increased' if rental_change > 0 else 'decreased' if rental_change < 0 else 'were unchanged'} "
        f"{abs(demand_change_pct):.1f}% week over week "
        f"({rental_now:,} vs {rental_previous:,})."
    )
    demand_status = "Growth" if rental_change > 0 else "Decline" if rental_change < 0 else "Stable"
else:
    demand_text = (
        f"{rental_now:,} rental starts this week; the previous week had no recorded starts, "
        "so a percentage comparison is not meaningful."
    )
    demand_status = "New baseline"

# Collections movement.
if collections_previous > 0:
    collections_change_pct = collections_change / collections_previous * 100
    collections_text = (
        f"Successful collections {'increased' if collections_change > 0 else 'decreased' if collections_change < 0 else 'were unchanged'} "
        f"{abs(collections_change_pct):.1f}% week over week "
        f"({format_inr(collections_now)} vs {format_inr(collections_previous)})."
    )
    collections_status = "Up" if collections_change > 0 else "Down" if collections_change < 0 else "Stable"
else:
    collections_text = (
        f"Collections were {format_inr(collections_now)} this week; "
        "the previous week had no recorded successful collections."
    )
    collections_status = "New baseline"

# Payment reliability: avoid over-interpreting low transaction volumes.
if total_attempts < 10:
    payment_text = (
        f"Only {total_attempts} payment attempts were recorded this week. "
        "Treat the success rate as directional until transaction volume is higher."
    )
    payment_status = "Low volume"
elif pd.notna(success_change):
    payment_text = (
        f"Payment success rate {'improved' if success_change > 0 else 'fell' if success_change < 0 else 'was unchanged'} "
        f"by {abs(success_change):.1f} percentage points versus the previous week "
        f"({success_now:.1f}% vs {success_previous:.1f}%)."
    )
    payment_status = "Improved" if success_change > 0 else "Needs attention" if success_change < 0 else "Stable"
else:
    payment_text = "There are not enough comparable payment attempts to assess week-over-week reliability."
    payment_status = "Insufficient comparison"


def _segment_leaders(data):
    """Return largest absolute gainer and decliner without overstating percentages."""
    if data.empty or "Change" not in data.columns:
        return None, None

    positive = data.loc[data["Change"] > 0]
    negative = data.loc[data["Change"] < 0]

    gainer = (
        positive.sort_values("Change", ascending=False).iloc[0]
        if not positive.empty else None
    )
    decliner = (
        negative.sort_values("Change", ascending=True).iloc[0]
        if not negative.empty else None
    )
    return gainer, decliner


def _movement_row(label, segment, change, direction):
    if segment is None:
        return (
            '<div class="mgmt-movement-row">'
            '<span class="mgmt-movement-label">' + escape(label) + '</span>'
            '<span class="mgmt-movement-name">No net movement</span>'
            '<span class="mgmt-change neutral">—</span></div>'
        )
    css_class = "up" if direction == "up" else "down"
    sign = "+" if change > 0 else ""
    return (
        '<div class="mgmt-movement-row">'
        '<span class="mgmt-movement-label">' + escape(label) + '</span>'
        '<span class="mgmt-movement-name">' + escape(str(segment)) + '</span>'
        '<span class="mgmt-change ' + css_class + '">' + sign
        + f"{int(change):,}" + ' rentals</span></div>'
    )


def _render_movement_card(title, data):
    gainer, decliner = _segment_leaders(data)
    if gainer is None and decliner is None:
        rows = (
            '<div class="mgmt-movement-row">'
            '<span class="mgmt-movement-name">No net movement across the compared segments.</span>'
            '</div>'
        )
    else:
        rows = ""
        if gainer is not None:
            rows += _movement_row(
                "Top gainer", gainer.name, int(gainer["Change"]), "up"
            )
        if decliner is not None:
            rows += _movement_row(
                "Largest decline", decliner.name, int(decliner["Change"]), "down"
            )
    return (
        '<div class="mgmt-movement-card">'
        '<div class="mgmt-movement-title">' + escape(title) + '</div>'
        '<div class="mgmt-movement-subtitle">Latest 4 weeks compared with the preceding 4 weeks</div>'
        + rows +
        '</div>'
    )


signal_cards = [
    _render_signal_card(
        "Demand", demand_status, demand_text, "demand", "Week-over-week · rental starts"
    ),
    _render_signal_card(
        "Collections", collections_status, collections_text, "collections",
        "Week-over-week · successful payment collections"
    ),
    _render_signal_card(
        "Payment reliability", payment_status, payment_text, "payments",
        "Week-over-week · successful attempts / all attempts"
    ),
]

st.markdown(
    '<div class="mgmt-grid">' + "".join(signal_cards) + '</div>',
    unsafe_allow_html=True,
)

movement_cards = [
    _render_movement_card("Category movement", category_momentum_data),
    _render_movement_card("City movement", city_momentum_data),
]
st.markdown(
    '<div class="mgmt-movement-grid">' + "".join(movement_cards) + '</div>',
    unsafe_allow_html=True,
)

st.markdown(
    '<div class="mgmt-footnote">'
    '<strong>How to read this:</strong> Signals compare the selected week with the prior week. '
    'Category and city movement compare two consecutive four-week periods. '
    'The readout identifies where to investigate; it does not infer causes. '
    'Interpret small segment counts cautiously.'
    '</div>',
    unsafe_allow_html=True,
)


# ============================================================
# 15. METRIC DEFINITIONS
# ============================================================

with st.expander("Metric definitions and reporting rules"):

    st.markdown(
        """
        - **New rental starts:** distinct rental IDs with start_date in the week.
        - **Successful collections:** sum of successful payment amounts by payment_date.
        - **Payment success rate:** successful payment rows divided by all payment rows.
        - **Failed-payment exposure:** count and gross amount of failed payment rows.
        - **Collections by category/city:** successful payment amounts grouped by payment_date in the selected week, attributed through rental_id and customer_id.
        - **Category/city momentum:** change in distinct rental starts across the latest four weeks versus the preceding four weeks. Percentage change is only meaningful when the comparison period has a non-zero baseline.
        - **Acquisition channel performance:** distinct rental starts grouped by the customer’s recorded original acquisition channel; this is not campaign-level attribution. No marketing spend, impressions, leads or CAC are available.
        - **Week definition:** Monday to Sunday.
        - **Comparison:** headline KPIs compare the selected complete week with the preceding complete week; segment momentum compares two consecutive four-week periods. Missing observations remain gaps and are not silently converted into zero activity.
        """
    )


# ============================================================
# 16. FOOTER
# ============================================================

st.caption(
    "Rental Business Analytics Weekly Analytics · Synthetic assignment data · Local files only"
)
