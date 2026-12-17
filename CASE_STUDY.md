# Rental Business Analytics — Case Study

## From transaction records to operational decision support

**Project type:** Independent analytical case study using synthetic data  
**Domain:** Customer, collections, payments, rental operations and business intelligence  
**Tools:** Python, Pandas, NumPy, Jupyter, Streamlit, Plotly, scikit-learn, statsmodels, Pytest, PowerShell

> The dataset represents a fictional rental business and is synthetic. The results below describe only this supplied dataset; they are not actual company operating results.

## 1. Business context

The project explores how a rental business could use customer, rental and payment records to monitor cash collections, understand customer payment activity, identify payment friction, spot operational exceptions and create a repeatable weekly reporting process.

The starting point is three related source files:

| Dataset | Rows | Grain |
|---|---:|---|
| Customers | 500 | One row per customer |
| Rentals | 660 | One row per rental |
| Payments | 2,155 | One row per payment attempt |

The work was organised around five questions:

1. Can the underlying data be trusted enough to support business reporting?
2. What do collections, customer activity and payment failures indicate?
3. What can a simple, defensible rental-start forecast support?
4. Which KPIs should a weekly business review monitor?
5. How can calculations, quality checks and publication be made repeatable?

## 2. Data foundation

Before calculating business metrics, the three files were profiled for schema consistency, missing values, key uniqueness, duplicate rows, referential integrity, amount consistency and chronology.

| Check | Result | Treatment |
|---|---:|---|
| Exact duplicate rows | 0 | No rows removed |
| Duplicate primary keys | 0 | Keys retained |
| Orphan rental-to-customer links | 0 | Relationships passed |
| Orphan payment-to-rental links | 0 | Relationships passed |
| Payment amount vs linked monthly rent | 2,155 / 2,155 matched | No mismatch found |
| Missing rental end dates | 237 (35.91%) | All belonged to active rentals; retained as expected missing values |
| Non-positive payment amounts | 0 | No action |

All supplied records were retained. Missing end dates were not imputed because the associated rentals were marked active.

### Why this mattered

The analysis treated data quality as part of the business answer rather than a preliminary cleaning chore. The goal was to avoid silently changing the denominator, removing legitimate active rentals or reporting metrics built on invalid relationships.

## 3. Business investigation and findings

### 3.1 Collections trend

Successful payments totalled **₹1,989,273** in the supplied period. Monthly collections peaked in June 2026 at **₹275,840** and were **₹182,129** in October, a decline of **₹93,711 (34.0%)** from the peak.

![Monthly successful collections](docs/figures/monthly-successful-collections.png)

The analysis decomposed the June-to-October movement by customer signup-month proxy, city and product category:

- Existing-customer collections declined by ₹48,358 (21.0%).
- The signup-month segment fell by ₹45,353 to zero in the observed October data. This is a signup-month proxy, not verified first-payment status; the absence of October/November signup cohorts in the supplied snapshot does not prove acquisition stopped.
- Bengaluru contributed approximately 24.4% of the net city-level decline.
- Four product categories—Refrigerator, AC, Washing Machine and Wardrobe—accounted for 62.58% of the net category decline.

**Business interpretation:** These cuts identify where to investigate first. They do not reveal whether demand, pricing, inventory, availability, acquisition or another factor caused the movement.

**Metric boundary:** This is successful cash collected by `payment_date`, not accounting revenue recognition. January and November are partial months.

### 3.2 Payment failures and recovery opportunity

The source contains **228 failed payment attempts** with a gross attempted value of **₹223,172**. A tenure analysis used signup date to payment date as *platform tenure* because customer date of birth was not present.

| Platform tenure at payment | Failed attempts | Gross failed value | Transaction failure rate |
|---|---:|---:|---:|
| 0–30 days | 51 | ₹52,149 | 7.70% |
| 31–90 days | 124 | ₹119,976 | 12.89% |
| 91–180 days | 53 | ₹51,047 | 9.98% |

![Failed payment value by platform tenure](docs/figures/failed-payment-by-tenure.png)

The 31–90-day band represented **53.76%** of gross failed-payment value and had the highest observed transaction failure rate.

**Business recommendation:** Pilot a reason-coded recovery workflow for eligible 31–90-day failures. Capture gateway response codes and distinguish technical failures, bank declines, payment-method issues and customer disputes. Match any retry or support action to the reason and measure recovered value, recovery time, cost and complaints.

An illustrative 10% recovery scenario on ₹119,976 is about **₹11,998**. This is scenario arithmetic, not measured recoverability or an achieved result.

### 3.3 Rental closure and payment reconciliation

The analysis found **332 payments after recorded rental end dates** across **168 rentals**. Of those transactions, 293 were successful and totalled **₹297,807**; 39 were failed and totalled ₹37,561. There were 164 consecutive payment intervals, with a median interval of 30 days.

![Post-end payment exceptions](docs/figures/post-end-payment-exceptions.png)

**Business interpretation:** The approximately monthly pattern makes this a useful closure-to-billing reconciliation investigation. Possible explanations include outstanding instalments, delayed collection, a final billing cycle or inaccurate closure dates.

**Business recommendation:** Before treating a post-end payment as an error, reconcile the service end date, outstanding obligation, final bill and payment status. Link each payment to an invoice or instalment identifier. The available data does not contain those identifiers, so the analysis does **not** establish overcollection.

### 3.4 Customer retention

Retention was defined as at least one successful payment in the target calendar month after signup. Each customer was counted once in the relevant cohort denominator.

Selected Month 3 results:

- Organic acquisition channel: **61.8%**
- Pune city segment: **67.2%**
- Study Table first-rental category: **38.2%**

These are descriptive differences, not causal effects. The supplied payment completeness watermark was manually maintained and unverified; retention should therefore be treated as provisional. Unobserved cohort periods remain unavailable rather than being filled with zero.

### 3.5 Weekly rental-start forecast

The target was distinct rental IDs by rental start date, grouped into Monday–Sunday weeks. Forty complete weeks were used; the last four complete weeks were held out for validation.

The four-week moving average was the best tested baseline:

| Model | MAE (rentals) | WAPE |
|---|---:|---:|
| Four-week moving average | 6.99 | 49.91% |
| Linear regression | 7.46 | 53.31% |
| Naive | 7.50 | 53.57% |
| Simple exponential smoothing | 7.50 | 53.57% |
| ARIMA (1,1,0) | 7.50 | 53.57% |
| Holt | 7.66 | 54.68% |

**Interpretation:** The moving average won among the tested baselines, but a WAPE of 49.91% is high. It can serve as a rough planning reference only. It should not be used for precise inventory allocation or presented as a dependable demand forecast.

## 4. KPI dashboard and reporting design

The Streamlit app separates a weekly performance overview from a customer-retention analysis page. A reusable calculation layer defines the reporting grain and date/status filters instead of embedding business logic separately in every visual.

The KPI framework covers:

- Successful collections
- Payment success rate
- Gross failed-payment value
- Distinct rental starts
- Active rentals
- Post-end payment exceptions
- Customer payment failure rate
- M1, M3 and M6 payment-activity retention

Weeks use Monday–Sunday boundaries. Partial periods and immature cohorts are labelled rather than silently treated as full periods or zeroes.

## 5. Automation and engineering

The weekly workflow is modular:

1. **Source validation:** required columns, types, keys, relationships, dates, statuses and positive amounts.
2. **Deterministic calculations:** weekly KPI and retention outputs are calculated in Python.
3. **Quality checks:** findings are severity-classified; critical failures block release.
4. **Optional commentary:** the AI commentary interface receives validated aggregates, not raw source rows or authority to calculate KPIs.
5. **Publication:** run-specific outputs are published atomically with manifests and SHA-256 integrity checks.
6. **Operations:** a Windows Task Scheduler wrapper, run status, logs and diagnostics support local execution.

The current test suite contains eight test modules and **68 tests passed** when run against the uploaded project bundle during repository preparation.

## 6. What is implemented — and what is not

| Capability | Status in this project |
|---|---|
| Four analysis notebooks | Implemented |
| Streamlit weekly dashboard | Implemented |
| Retention analysis page | Implemented |
| Reusable KPI and retention calculations | Implemented |
| Source validation and QA release gate | Implemented |
| Run manifests and SHA-256 integrity checks | Implemented |
| Atomic publication and idempotency controls | Implemented |
| Windows scheduled-run scripts | Implemented for an interactive user session |
| Automatic source-file landing | Not implemented; input refresh is manual |
| Dashboard consuming the latest approved pipeline publication | Not implemented; dashboard reads local source files directly |
| Live external AI provider | Not configured |
| Email/Teams notifications | Not configured |
| Unattended cloud deployment | Not implemented |

The work demonstrates a locally tested, scheduled analytics workflow. It is not represented as a fully unattended production service.

## 7. Recommendations and next steps

| Area | Recommendation | What should be measured next |
|---|---|---|
| Collections decline | Investigate city/category movements alongside starts, availability and pricing | Collections, starts, inventory availability and realised price by segment |
| Payment failures | Pilot a reason-coded recovery process for the 31–90-day tenure band | Eligible value, recovery rate, time, cost and customer complaints |
| Rental closure | Reconcile recorded service end dates to invoice/instalment obligations | Validly linked post-end payments and unresolved exceptions |
| Retention | Improve source completeness and validate cohort maturity before action | Verified M1/M3/M6 activity with stable definitions |
| Forecasting | Refresh with more complete history and compare against simple baselines | Rolling holdout error, bias and segment-level forecast stability |

## 8. Limitations

- The dataset is synthetic and represents a fictional business.
- Collections are grouped by payment date and are not accounting revenue.
- Signup-month new/existing decomposition is a proxy, not verified first-payment status.
- Payment failures are gross attempted value, not confirmed permanently lost revenue.
- Later same-amount payments do not prove settlement of the same instalment without an invoice/instalment identifier.
- Retention measures successful-payment activity in a calendar month; it is not continuous rental or permanent churn.
- The source completeness watermark is manually maintained and unverified; cohort retention is provisional.
- The forecast's holdout WAPE is high and limits its operational use.
- Source-file landing, dashboard-to-publication integration, live AI provider configuration, notifications and unattended deployment remain outside the implemented scope.

## 9. What this project demonstrates

This work connects the full analytical cycle:

**Source validation → business investigation → metric definition → forecasting → dashboard reporting → quality-controlled automation → operational recommendations.**

The emphasis is not only on producing a chart. It is on understanding what a metric measures, checking the data behind it, identifying where a business should investigate, and being explicit about what the evidence cannot prove.
