
import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from src.data_loader import load_data
from src.theme import apply_theme, render_kpi_card, COLORS


# ============================================================
# 1. PAGE CONFIGURATION
# ============================================================

st.set_page_config(
    page_title="Rental Business Analytics | Customer Retention",
    page_icon="👥",
    layout="wide",
    initial_sidebar_state="expanded",
)

apply_theme()


# ============================================================
# 2. LOAD SOURCE DATA
# ============================================================

try:
    customers, rentals, payments = load_data()

except Exception as exc:
    st.error(f"Unable to load source data: {exc}")
    st.stop()


# Actual source columns confirmed from the supplied files.
required_columns = {
    "customers": {
        "customer_id", "city", "signup_date", "channel"
    },
    "rentals": {
        "rental_id", "customer_id",
        "product_category", "start_date"
    },
    "payments": {
        "rental_id", "payment_date", "status", "status_clean"
    },
}

for name, df, required in [
    ("customers", customers, required_columns["customers"]),
    ("rentals", rentals, required_columns["rentals"]),
    ("payments", payments, required_columns["payments"]),
]:

    missing = required - set(df.columns)

    if missing:
        st.error(
            f"{name}.txt is missing columns: "
            f"{', '.join(sorted(missing))}"
        )
        st.stop()


# Work on copies. Do not modify source DataFrames.
customers = customers.copy()
rentals = rentals.copy()
payments = payments.copy()



# ============================================================
# 3. DATA PREPARATION — NO SILENT ROW REMOVAL
# ============================================================

customers = customers.copy()
rentals = rentals.copy()
payments = payments.copy()

# Parse signup date, which is needed for cohort assignment.
customers["signup_date"] = pd.to_datetime(
    customers["signup_date"], errors="coerce"
)

# Normalise relationship keys consistently.
for df, column in [
    (customers, "customer_id"),
    (rentals, "customer_id"),
    (rentals, "rental_id"),
    (payments, "rental_id"),
]:
    df[column] = df[column].astype("string").str.strip()

# Stop rather than silently dropping invalid records.
for name, df, columns in [
    ("customers", customers, ["customer_id", "signup_date"]),
    ("rentals", rentals, ["rental_id", "customer_id", "start_date"]),
    ("payments", payments, ["rental_id", "payment_date"]),
]:
    if df[columns].isna().any().any():
        st.error(f"{name} contains missing required values.")
        st.stop()

# Normalise descriptive segment fields.
customers["channel"] = (
    customers["channel"].fillna("Unknown").astype(str).str.strip()
)

customers["city"] = (
    customers["city"].fillna("Unknown").astype(str).str.strip()
)

payments["status_clean"] = (
    payments["status_clean"].astype(str).str.strip().str.lower()
)

# Source-specific payment status.
successful_payments = payments[
    payments["status_clean"] == "success"
].copy()

if successful_payments.empty:
    st.error("No successful payments found.")
    st.stop()


# ============================================================
# 4. RELATIONSHIP VALIDATION
# ============================================================

# Recheck row-level relationships before retention calculations.
rental_customer_check = rentals.merge(
    customers[["customer_id"]],
    on="customer_id",
    how="left",
    indicator=True,
    validate="many_to_one",
)

orphan_rental_rows = (
    rental_customer_check["_merge"] == "left_only"
).sum()

payment_rental_check = payments.merge(
    rentals[["rental_id"]],
    on="rental_id",
    how="left",
    indicator=True,
    validate="many_to_one",
)

orphan_payment_rows = (
    payment_rental_check["_merge"] == "left_only"
).sum()

if orphan_rental_rows or orphan_payment_rows:
    st.error(
        f"Relationship validation failed: "
        f"{orphan_rental_rows} orphan rental rows and "
        f"{orphan_payment_rows} orphan payment rows."
    )
    st.stop()

relationships_passed = (
    orphan_rental_rows == 0 and orphan_payment_rows == 0
)

# ============================================================
# 5. CUSTOMER COHORTS
# ============================================================

customers["cohort_month"] = (
    customers["signup_date"].dt.to_period("M")
)

customers["channel"] = (
    customers["channel"]
    .fillna("Unknown")
    .astype(str)
    .str.strip()
)

customers["city"] = (
    customers["city"]
    .fillna("Unknown")
    .astype(str)
    .str.strip()
)

cohort_sizes = (
    customers.groupby("cohort_month")["customer_id"]
    .nunique()
)


# ============================================================
# 6. CUSTOMER PAYMENT ACTIVITY
# ============================================================

# Link successful payments to customers through rental_id.
payment_activity = successful_payments[
    ["rental_id", "payment_date"]
].merge(
    rentals[["rental_id", "customer_id"]],
    on="rental_id",
    how="inner",
    validate="many_to_one",
)

payment_activity["activity_month"] = (
    payment_activity["payment_date"].dt.to_period("M")
)

# Count a customer once per month, regardless of
# payment count or number of rentals.
customer_month_activity = payment_activity[
    ["customer_id", "activity_month"]
].drop_duplicates()


# ============================================================
# 7. OBSERVATION WINDOW
# ============================================================

max_payment_date = payments["payment_date"].max()
max_payment_period = max_payment_date.to_period("M")

# A month is treated as complete only if the latest
# available payment date reaches its calendar month-end.
if max_payment_date.day == max_payment_date.days_in_month:
    last_complete_month = max_payment_period
else:
    last_complete_month = max_payment_period - 1

# This is a data-boundary assumption. It does not prove
# that every transaction in that month is present.


# ============================================================
# 8. CUSTOMER-LEVEL RETENTION FLAGS
# ============================================================

activity_lookup = customer_month_activity.copy()
activity_lookup["retained"] = True

retention_base = customers[
    [
        "customer_id",
        "cohort_month",
        "channel",
        "city",
    ]
].copy()


for month_number in range(1, 7):

    target_column = f"M{month_number}_target"
    retained_column = f"M{month_number}_retained"
    mature_column = f"M{month_number}_mature"

    retention_base[target_column] = (
        retention_base["cohort_month"] + month_number
    )

    retention_base[mature_column] = (
        retention_base[target_column] <= last_complete_month
    )

    activity_for_month = activity_lookup.rename(
        columns={
            "activity_month": target_column,
            "retained": retained_column,
        }
    )

    retention_base = retention_base.merge(
        activity_for_month[
            ["customer_id", target_column, retained_column]
        ],
        on=["customer_id", target_column],
        how="left",
        validate="one_to_one",
    )

    retention_base[retained_column] = (
        retention_base[retained_column]
        .astype("boolean")
        .fillna(False)
        .to_numpy(dtype=bool)
    )


# ============================================================
# 9. COHORT RETENTION MATRIX
# ============================================================

cohort_rows = []

for cohort_month, cohort_group in retention_base.groupby(
    "cohort_month"
):

    cohort_size = cohort_group["customer_id"].nunique()

    row = {
        "cohort_month": cohort_month,
        "cohort_size": cohort_size,
    }

    for month_number in range(1, 7):

        mature_column = f"M{month_number}_mature"
        retained_column = f"M{month_number}_retained"

        mature_group = cohort_group[
            cohort_group[mature_column]
        ]

        if mature_group.empty:
            row[f"M{month_number}"] = np.nan

        else:
            retained_count = mature_group[
                retained_column
            ].sum()

            row[f"M{month_number}"] = (
                retained_count / cohort_size * 100
            )

    cohort_rows.append(row)


cohort_table = pd.DataFrame(cohort_rows).sort_values(
    "cohort_month"
)

month_columns = [f"M{i}" for i in range(1, 7)]


# ============================================================
# 10. POOLED RETENTION KPIs
# ============================================================

def calculate_pooled_retention(month_number):

    mature_column = f"M{month_number}_mature"
    retained_column = f"M{month_number}_retained"

    mature_customers = retention_base[
        retention_base[mature_column]
    ]

    if mature_customers.empty:
        return np.nan, 0, 0

    denominator = mature_customers["customer_id"].nunique()

    numerator = mature_customers.loc[
        mature_customers[retained_column],
        "customer_id",
    ].nunique()

    rate = numerator / denominator * 100

    return rate, numerator, denominator


m1_rate, m1_num, m1_den = calculate_pooled_retention(1)
m3_rate, m3_num, m3_den = calculate_pooled_retention(3)
m6_rate, m6_num, m6_den = calculate_pooled_retention(6)

# ============================================================
# 10A. INDEPENDENT RETENTION RECONCILIATION
# ============================================================

# Build a separate source-level activity table.
# This does not use retention_base or its retained flags.

audit_customers = customers[
    ["customer_id", "signup_date"]
].copy()

audit_customers["cohort_month"] = (
    audit_customers["signup_date"].dt.to_period("M")
)

audit_payments = successful_payments[
    ["rental_id", "payment_date"]
].merge(
    rentals[["rental_id", "customer_id"]],
    on="rental_id",
    how="inner",
    validate="many_to_one",
)

audit_payments["activity_month"] = (
    audit_payments["payment_date"].dt.to_period("M")
)

# One customer can count only once in a calendar month.
audit_activity = audit_payments[
    ["customer_id", "activity_month"]
].drop_duplicates()

# Connect each customer's signup cohort to their activity.
audit_activity = audit_activity.merge(
    audit_customers,
    on="customer_id",
    how="inner",
    validate="many_to_one",
)

audit_rows = []

for month_number in [1, 3, 6]:

    eligible = audit_customers[
        audit_customers["cohort_month"] + month_number
        <= last_complete_month
    ].copy()

    eligible["target_month"] = (
        eligible["cohort_month"] + month_number
    )

    retained = eligible.merge(
        audit_activity[
            ["customer_id", "activity_month"]
        ],
        left_on=["customer_id", "target_month"],
        right_on=["customer_id", "activity_month"],
        how="inner",
        validate="one_to_one",
    )

    denominator = eligible["customer_id"].nunique()
    numerator = retained["customer_id"].nunique()

    independent_rate = (
        numerator / denominator * 100
        if denominator else np.nan
    )

    audit_rows.append({
        "Metric": f"M{month_number}",
        "Independent numerator": numerator,
        "Independent denominator": denominator,
        "Independent retention (%)": independent_rate,
    })

independent_audit = pd.DataFrame(audit_rows)

# Compare independent results with existing dashboard calculations.
existing_results = {
    "M1": (m1_num, m1_den, m1_rate),
    "M3": (m3_num, m3_den, m3_rate),
    "M6": (m6_num, m6_den, m6_rate),
}

independent_audit["Dashboard numerator"] = (
    independent_audit["Metric"]
    .map(lambda x: existing_results[x][0])
)

independent_audit["Dashboard denominator"] = (
    independent_audit["Metric"]
    .map(lambda x: existing_results[x][1])
)

independent_audit["Dashboard retention (%)"] = (
    independent_audit["Metric"]
    .map(lambda x: existing_results[x][2])
)

independent_audit["Numerator difference"] = (
    independent_audit["Independent numerator"]
    - independent_audit["Dashboard numerator"]
)

independent_audit["Denominator difference"] = (
    independent_audit["Independent denominator"]
    - independent_audit["Dashboard denominator"]
)

independent_audit["Rate difference (pp)"] = (
    independent_audit["Independent retention (%)"]
    - independent_audit["Dashboard retention (%)"]
)

# Store the result for the QA section at the bottom of the page.
audit_passed = (
    independent_audit["Numerator difference"].eq(0).all()
    and independent_audit["Denominator difference"].eq(0).all()
    and independent_audit["Rate difference (pp)"].abs().lt(1e-9).all()
)

# ============================================================
# 10B. COHORT MATRIX RECONCILIATION
# ============================================================

cohort_audit_rows = []

for cohort_month in sorted(audit_customers["cohort_month"].dropna().unique()):

    cohort_customers = audit_customers[
        audit_customers["cohort_month"] == cohort_month
    ].copy()

    cohort_size = cohort_customers["customer_id"].nunique()

    for month_number in range(1, 7):

        target_month = cohort_month + month_number

        # Skip months outside the observation window.
        if target_month > last_complete_month:
            continue

        eligible_ids = set(cohort_customers["customer_id"])

        retained_ids = set(
            audit_activity.loc[
                audit_activity["activity_month"] == target_month,
                "customer_id"
            ]
        )

        retained_count = len(eligible_ids.intersection(retained_ids))

        independent_rate = (
            retained_count / cohort_size * 100
            if cohort_size else np.nan
        )

        dashboard_row = cohort_table.loc[
            cohort_table["cohort_month"] == cohort_month
        ]

        dashboard_rate = (
            dashboard_row.iloc[0][f"M{month_number}"]
            if not dashboard_row.empty
            else np.nan
        )

        cohort_audit_rows.append({
            "Cohort": str(cohort_month),
            "Month": f"M{month_number}",
            "Cohort size": cohort_size,
            "Independent retained": retained_count,
            "Independent retention (%)": independent_rate,
            "Dashboard retention (%)": dashboard_rate,
            "Difference (pp)": independent_rate - dashboard_rate
        })


cohort_audit = pd.DataFrame(cohort_audit_rows)

cohort_audit_passed = (
    cohort_audit["Difference (pp)"]
    .abs()
    .lt(1e-9)
    .all()
)

# ============================================================
# 11. SEGMENT RETENTION
# ============================================================

def calculate_segment_retention(segment_column):

    mature = retention_base[
        retention_base["M3_mature"]
    ].copy()

    mature = mature.dropna(subset=[segment_column])

    if mature.empty:
        return pd.DataFrame()

    result = (
        mature.groupby(segment_column)
        .agg(
            customers=("customer_id", "nunique"),
            retained=("M3_retained", "sum"),
        )
        .reset_index()
    )

    result["retention"] = (
        result["retained"] / result["customers"] * 100
    )

    return result.sort_values(
        "retention",
        ascending=False,
    )


channel_data = calculate_segment_retention("channel")
city_data = calculate_segment_retention("city")


# ============================================================
# 12. FIRST RENTED CATEGORY
# ============================================================

first_rentals = rentals.dropna(
    subset=["customer_id", "start_date", "product_category"]
).copy()

first_rentals = first_rentals.sort_values(
    ["customer_id", "start_date"]
)

first_dates = (
    first_rentals.groupby("customer_id")["start_date"]
    .min()
    .rename("first_rental_date")
)

first_rentals = first_rentals.merge(
    first_dates,
    on="customer_id",
    how="inner",
)

first_rentals = first_rentals[
    first_rentals["start_date"]
    == first_rentals["first_rental_date"]
]

# Exclude customers with multiple product categories
# on their earliest rental date.
category_counts = (
    first_rentals.groupby("customer_id")["product_category"]
    .nunique()
)

unambiguous_ids = category_counts[
    category_counts == 1
].index

first_category = (
    first_rentals[
        first_rentals["customer_id"].isin(unambiguous_ids)
    ]
    .drop_duplicates("customer_id")
    [["customer_id", "product_category"]]
    .rename(
        columns={
            "product_category": "first_rented_category"
        }
    )
)

category_base = retention_base.merge(
    first_category,
    on="customer_id",
    how="inner",
    validate="one_to_one",
)

mature_category = category_base[
    category_base["M3_mature"]
].copy()

category_data = (
    mature_category.groupby("first_rented_category")
    .agg(
        customers=("customer_id", "nunique"),
        retained=("M3_retained", "sum"),
    )
    .reset_index()
)

if not category_data.empty:

    category_data["retention"] = (
        category_data["retained"]
        / category_data["customers"] * 100
    )

    category_data = category_data.sort_values(
        "retention",
        ascending=False,
    )


# ============================================================
# 12A. INDEPENDENT SEGMENT RETENTION VALIDATION
# ============================================================

# Rebuild customer-level segment data independently.
audit_segments = audit_customers.merge(
    customers[["customer_id", "channel", "city"]],
    on="customer_id",
    how="left",
    validate="one_to_one"
)

audit_segments["M3_target"] = (
    audit_segments["cohort_month"] + 3
)

# Only customers whose M3 month is fully observable.
audit_segments = audit_segments[
    audit_segments["M3_target"] <= last_complete_month
].copy()

# Independently identify M3 retained customers.
m3_activity_ids = set(
    audit_activity.loc[
        audit_activity["activity_month"].notna(),
        "customer_id"
    ]
)

# Retention must be checked against each customer's own M3 month.
audit_segments = audit_segments.merge(
    audit_activity.rename(
        columns={"activity_month": "activity_target"}
    ),
    left_on=["customer_id", "M3_target"],
    right_on=["customer_id", "activity_target"],
    how="left",
    validate="one_to_one"
)

audit_segments["independent_retained"] = (
    audit_segments["activity_target"].notna()
)


def independent_segment_result(data, segment_column):

    result = (
        data.groupby(segment_column, dropna=False)
        .agg(
            customers=("customer_id", "nunique"),
            retained=("independent_retained", "sum")
        )
        .reset_index()
    )

    result["retention"] = (
        result["retained"] / result["customers"] * 100
    )

    return result


def compare_segment_results(
    independent,
    dashboard,
    segment_column,
):
    comparison = independent.merge(
        dashboard[
            [segment_column, "customers", "retained", "retention"]
        ],
        on=segment_column,
        how="outer",
        suffixes=("_independent", "_dashboard"),
        indicator=True
    )

    comparison["customers_match"] = (
        comparison["customers_independent"]
        == comparison["customers_dashboard"]
    )

    comparison["retained_match"] = (
        comparison["retained_independent"]
        == comparison["retained_dashboard"]
    )

    comparison["rate_difference_pp"] = (
        comparison["retention_independent"]
        - comparison["retention_dashboard"]
    )

    passed = (
        comparison["_merge"].eq("both").all()
        and comparison["customers_match"].all()
        and comparison["retained_match"].all()
        and comparison["rate_difference_pp"].abs().lt(1e-9).all()
    )

    return comparison, passed


# Independent channel and city results.
audit_channel = independent_segment_result(
    audit_segments, "channel"
)

audit_city = independent_segment_result(
    audit_segments, "city"
)

# Independently reconstruct first rented category.
audit_first_rentals = rentals.dropna(
    subset=["customer_id", "start_date", "product_category"]
).copy()

audit_first_rentals = audit_first_rentals.sort_values(
    ["customer_id", "start_date"]
)

audit_first_rentals["first_date"] = (
    audit_first_rentals.groupby("customer_id")["start_date"]
    .transform("min")
)

audit_first_rentals = audit_first_rentals[
    audit_first_rentals["start_date"]
    == audit_first_rentals["first_date"]
]

audit_category_counts = (
    audit_first_rentals.groupby("customer_id")["product_category"]
    .nunique()
)

audit_unambiguous = audit_category_counts[
    audit_category_counts == 1
].index

audit_first_category = (
    audit_first_rentals[
        audit_first_rentals["customer_id"].isin(audit_unambiguous)
    ]
    .drop_duplicates("customer_id")
    [["customer_id", "product_category"]]
    .rename(columns={"product_category": "first_rented_category"})
)

audit_category_base = audit_segments.merge(
    audit_first_category,
    on="customer_id",
    how="inner",
    validate="one_to_one"
)

audit_category = independent_segment_result(
    audit_category_base, "first_rented_category"
)

# Compare all three segments.
st.markdown("### Segment validation results")

channel_comparison, channel_pass = compare_segment_results(
    audit_channel, channel_data, "channel"
)

city_comparison, city_pass = compare_segment_results(
    audit_city, city_data, "city"
)

category_comparison, category_pass = compare_segment_results(
    audit_category,
    category_data,
    "first_rented_category"
)

all_segment_checks_passed = (
    channel_pass and city_pass and category_pass
)



# ============================================================
# 13. SIDEBAR
# ============================================================

with st.sidebar:

    with st.container(border=True):
        st.markdown("## Rental Business Analytics")
        st.caption("CUSTOMER ANALYTICS")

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

    with st.container(border=True):

        st.markdown("**ANALYSIS SCOPE**")
        st.caption("Signup cohorts")
        st.caption("Acquisition channels")
        st.caption("Cities")
        st.caption("First rented category")

    with st.container(border=True):

        st.markdown("**DATA SOURCES**")
        st.caption("Customers · Rentals · Payments")
        st.divider()

        st.caption(
            f"Last complete month: {last_complete_month}"
        )


# ============================================================
# 14. PAGE HEADER
# ============================================================

st.markdown(
    '<div class="eyebrow">CUSTOMER INTELLIGENCE</div>',
    unsafe_allow_html=True,
)

st.markdown(
    '<h1 class="page-title">Customer retention</h1>',
    unsafe_allow_html=True,
)

st.markdown(
    '<div class="page-subtitle">'
    'Understand repeat customer activity across signup cohorts '
    'and acquisition segments.'
    '</div>',
    unsafe_allow_html=True,
)

st.markdown(
    '<div class="context-note">'
    '<b>Retention definition:</b> A customer is retained if they '
    'make at least one successful payment in the target calendar '
    'month. The denominator is the original signup cohort.'
    '</div>',
    unsafe_allow_html=True,
)


# ============================================================
# 15. RETENTION KPI CARDS
# ============================================================

st.markdown("")

kpi1, kpi2, kpi3 = st.columns(3, gap="medium")

with kpi1:
    render_kpi_card(
        "M1 retention",
        f"{m1_rate:.1f}%" if pd.notna(m1_rate) else "N/A",
        f"{m1_num:,} of {m1_den:,} eligible customers",
        positive=None,
    )

with kpi2:
    render_kpi_card(
        "M3 retention",
        f"{m3_rate:.1f}%" if pd.notna(m3_rate) else "N/A",
        f"{m3_num:,} of {m3_den:,} eligible customers",
        positive=None,
    )

with kpi3:
    render_kpi_card(
        "M6 retention",
        f"{m6_rate:.1f}%" if pd.notna(m6_rate) else "N/A",
        f"{m6_num:,} of {m6_den:,} eligible customers",
        positive=None,
    )


# ============================================================
# 16. COHORT RETENTION HEATMAP
# ============================================================

st.markdown("")

st.markdown(
    '<div class="section-title">1. Cohort retention</div>',
    unsafe_allow_html=True,
)

st.markdown(
    '<div class="section-caption">'
    'Percentage of each original signup cohort with successful '
    'payment activity in subsequent months.'
    '</div>',
    unsafe_allow_html=True,
)

heatmap_data = cohort_table.set_index(
    "cohort_month"
)[month_columns]

heatmap = go.Figure(
    data=go.Heatmap(
        z=heatmap_data.values,
        x=month_columns,
        y=[str(period) for period in heatmap_data.index],
        colorscale=[
            [0, "#F8E3E3"],
            [0.5, "#DCE8F2"],
            [1, "#4779A8"],
        ],
        zmin=0,
        zmax=100,
        text=[
            [
                f"{value:.1f}%" if pd.notna(value) else ""
                for value in row
            ]
            for row in heatmap_data.values
        ],
        texttemplate="%{text}",
        textfont={
            "color": "#252525",
            "size": 11,
        },
        colorbar={
            "title": {
                "text": "Retention %",
                "font": {"color": "#252525"},
            },
            "tickfont": {"color": "#555555"},
        },
        hovertemplate=(
            "Signup cohort: %{y}<br>"
            "Period: %{x}<br>"
            "Retention: %{z:.1f}%"
            "<extra></extra>"
        ),
    )
)

heatmap.update_layout(
    template="plotly_white",
    paper_bgcolor=COLORS["surface"],
    plot_bgcolor=COLORS["surface"],
    font={
        "color": COLORS["text"],
        "size": 12,
    },
    height=max(350, len(heatmap_data) * 38),
    margin={"l": 15, "r": 15, "t": 15, "b": 15},
    xaxis={
    "title": "Months after signup",
    "tickfont": {"color": "#555555", "size": 12},
    "title_font": {"color": "#252525", "size": 13},
    "showgrid": False,
    "zeroline": False,
    },
    yaxis={
    "title": "Signup cohort",
    "tickfont": {"color": "#555555", "size": 12},
    "title_font": {"color": "#252525", "size": 13},
    "showgrid": False,
    "zeroline": False,
    },
)

st.plotly_chart(
    heatmap,
    use_container_width=True,
    config={"displayModeBar": False},
)


# ============================================================
# 17. RETENTION BY CUSTOMER SEGMENT
# ============================================================

st.markdown("")

st.markdown(
    '<div class="section-title">2. Retention by customer segment</div>',
    unsafe_allow_html=True,
)

st.markdown(
    '<div class="section-caption">'
    'M3 retention among customers whose third month is fully observed.'
    '</div>',
    unsafe_allow_html=True,
)


def render_segment_chart(data, segment_column):

    if data.empty:
        st.info("No mature customers available for this segment.")
        return

    fig = go.Figure(
        go.Bar(
            x=data["retention"],
            y=data[segment_column],
            orientation="h",
            marker_color=COLORS["blue"],
            text=data["retention"].map(
                lambda value: f"{value:.1f}%"
            ),
            textposition="outside",
            customdata=data["customers"],
            hovertemplate=(
                "%{y}<br>"
                "M3 retention: %{x:.1f}%<br>"
                "Customers: %{customdata}"
                "<extra></extra>"
            ),
        )
    )

    upper_limit = min(
        110,
        max(100, data["retention"].max() + 10),
    )

    fig.update_layout(
        template="plotly_white",
        paper_bgcolor=COLORS["surface"],
        plot_bgcolor=COLORS["surface"],
        font={
            "color": COLORS["text"],
            "size": 12,
        },
        height=max(300, len(data) * 42),
        margin={"l": 15, "r": 65, "t": 20, "b": 15},
        xaxis={
            "title": "M3 retention (%)",
            "range": [0, upper_limit],
            "gridcolor": COLORS["grid"],
            "ticksuffix": "%",
            "tickfont": {"color": "#555555", "size": 11},
            "title_font": {"color": "#252525", "size": 12},
        },
        yaxis={
            "title": None,
            "autorange": "reversed",
            "tickfont": {"color": "#555555", "size": 12},
        },
        showlegend=False,
    )

    st.plotly_chart(
        fig,
        use_container_width=True,
        config={"displayModeBar": False},
    )


tab1, tab2, tab3 = st.tabs(
    [
        "Acquisition channel",
        "City",
        "First rented category",
    ]
)

with tab1:
    render_segment_chart(channel_data, "channel")

with tab2:
    render_segment_chart(city_data, "city")

with tab3:
    render_segment_chart(
        category_data,
        "first_rented_category",
    )


# ============================================================
# 18. INTERPRETATION
# ============================================================

st.markdown(
    '<div class="context-note">'
    '<b>Interpretation:</b> These results measure payment activity, '
    'not confirmed rental continuity or permanent customer churn. '
    'Segment comparisons are descriptive and do not establish causation.'
    '</div>',
    unsafe_allow_html=True,
)


# ============================================================
# 19. CALCULATION QA — COLLAPSED BY DEFAULT
# ============================================================

# Validation is a developer/analyst control, not a business insight.
# Keep the calculations above, but place the detailed evidence here so
# dashboard users see KPIs and analysis before technical reconciliation.

with st.expander("Calculation validation (QA) — expand to inspect", expanded=False):

    st.markdown("#### Source relationships")
    if relationships_passed:
        st.success(
            "PASS: All rental records map to customers and all payment "
            "records map to rentals."
        )
    else:
        st.error(
            f"FAIL: {orphan_rental_rows} orphan rental rows and "
            f"{orphan_payment_rows} orphan payment rows."
        )

    st.markdown("#### Independent pooled retention reconciliation")
    st.dataframe(
        independent_audit.round(4),
        use_container_width=True,
        hide_index=True,
    )
    if audit_passed:
        st.success(
            "PASS: Independent M1, M3 and M6 numerators, denominators "
            "and rates match the dashboard calculations."
        )
    else:
        st.error("FAIL: Pooled retention calculations do not reconcile.")

    st.markdown("#### Cohort-level retention reconciliation")
    st.dataframe(
        cohort_audit.round(4),
        use_container_width=True,
        hide_index=True,
    )
    if cohort_audit_passed:
        st.success(
            "PASS: Every mature cohort-month retention value matches "
            "the independent calculation."
        )
    else:
        st.error("FAIL: Cohort-level retention discrepancies detected.")

    st.markdown("#### Segment-level M3 reconciliation")

    st.markdown("**Acquisition channel**")
    st.dataframe(
        channel_comparison.round(4),
        use_container_width=True,
        hide_index=True,
    )
    if channel_pass:
        st.success("PASS: Acquisition channel results reconcile.")
    else:
        st.error("FAIL: Acquisition channel results do not reconcile.")

    st.markdown("**City**")
    st.dataframe(
        city_comparison.round(4),
        use_container_width=True,
        hide_index=True,
    )
    if city_pass:
        st.success("PASS: City results reconcile.")
    else:
        st.error("FAIL: City results do not reconcile.")

    st.markdown("**First rented category**")
    st.dataframe(
        category_comparison.round(4),
        use_container_width=True,
        hide_index=True,
    )
    if category_pass:
        st.success("PASS: First rented category results reconcile.")
    else:
        st.error("FAIL: First rented category results do not reconcile.")

    if relationships_passed and audit_passed and cohort_audit_passed and all_segment_checks_passed:
        st.success(
            "OVERALL QA PASS: Source relationships, pooled retention, "
            "cohort retention and all segment-level M3 calculations reconcile."
        )
    else:
        st.error(
            "OVERALL QA FAIL: Do not sign off the retention dashboard "
            "until every failed check is investigated."
        )


# ============================================================
# 19. METHODOLOGY
# ============================================================

with st.expander("Methodology and validation notes"):

    st.markdown(
        f"""
        - Signup cohort: calendar month of customer signup.
        - M1: following calendar month.
        - M3: third calendar month after signup.
        - M6: sixth calendar month after signup.
        - Retained: at least one successful payment in the target month.
        - Denominator: all customers in the original signup cohort.
        - Customers count once per target month, regardless of payment count.
        - Immature periods are blank, not zero.
        - Latest payment date: {max_payment_date:%d %b %Y}.
        - Last complete observation month assumed: {last_complete_month}.
        - Segment results use M3 and only mature customer cohorts.
        - First-category results exclude customers with ambiguous
          first-rental categories.

        **Observation limitation:** A month is treated as complete based
        on the latest available payment date. This assumes the source data
        is sufficiently complete through that date.
        """
    )


# ============================================================
# 20. FOOTER
# ============================================================

st.caption(
    "Rental Business Analytics Customer Analytics · Synthetic assignment data · Local files only"
)
