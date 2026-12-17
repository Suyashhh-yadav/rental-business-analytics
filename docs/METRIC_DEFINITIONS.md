# Metric definitions and interpretation rules

| Metric | Definition | Calculation grain | Important boundary |
|---|---|---|---|
| Successful collections | Sum of successful payment amounts | Payment date by week/month | Cash collections, not accounting revenue |
| Payment success rate | Successful payment attempts / all payment attempts | Payment attempts in the period | Count transactions, not unique customers |
| Gross failed-payment value | Sum of amounts on failed attempts | Payment date by week/segment | Not confirmed permanent loss or recoverable value |
| New rental starts | Distinct rental IDs by rental start date | Monday–Sunday week | One rental ID counted once |
| Active rentals | Distinct rental IDs marked active in the source snapshot | Snapshot | Depends on source status freshness |
| Post-end payment exceptions | Payments later than the linked recorded rental end date | Payment transaction | Reconciliation flag, not proof of overcollection |
| M1/M3/M6 payment-activity retention | Customers in signup cohort with at least one successful payment in the corresponding elapsed calendar month / original cohort size | Signup-month cohort | Not continuous rental or permanent churn; show only mature periods |
| Customer payment failure rate | Customers with failed attempts / customers with payment attempts | Customer segment | Distinct customers, not transaction failure rate |

## Date and cohort conventions

- Weekly reporting uses Monday through Sunday.
- Successful collections are grouped by `payment_date`.
- Rental starts are grouped by `start_date`.
- Signup cohorts use the calendar month of `signup_date`.
- Month 1 is the next calendar month after signup; Month 2 and Month 3 follow the same convention.
- A customer is counted once per target cohort month if at least one successful payment occurs in that month.
- Incomplete weeks and immature cohort periods remain explicitly labelled or unavailable, not silently treated as complete or zero.

## Source and denominator safeguards

- Joins follow `rentals.customer_id → customers.customer_id` and `payments.rental_id → rentals.rental_id`.
- Distinct IDs are used where the metric is an entity count.
- The new-versus-existing collections split uses signup month as a proxy. It is not verified first-payment status.
- Platform tenure is calculated from signup date to payment date because date of birth is not present.
- A payment after a recorded rental end date must be reconciled against service end, invoice/installment and payment obligation before deciding whether it is valid.
- No numerical operating targets are assumed because the synthetic dataset provides no approved business targets.
