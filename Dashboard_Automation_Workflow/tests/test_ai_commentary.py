
import pandas as pd
import pytest

from src.ai_commentary import (
    CommentaryValidationError,
    build_metric_registry,
    generate_commentary,
    render_weekly_summary,
    validate_commentary,
)


def test_metric_registry_contains_only_deterministic_aggregates():
    weekly = pd.DataFrame(
        [
            {
                "new_rental_starts": 12,
                "successful_collections": 12500.0,
                "payment_success_rate": 80.0,
                "payment_attempts": 10,
                "successful_attempts": 8,
            }
        ],
        index=pd.to_datetime(["2026-10-05"]),
    )

    retention = pd.DataFrame(
        [
            {
                "metric": "M3",
                "retained_customers": 20,
                "eligible_customers": 40,
                "retention_pct": 50.0,
            }
        ]
    )

    registry = build_metric_registry(weekly, retention)

    assert registry["weekly.new_rental_starts"]["value"] == 12
    assert registry["retention.M3"]["value"] == 50.0


def test_valid_qualitative_commentary_is_accepted():
    registry = {
        "weekly.payment_success_rate": {"value": 80.0}
    }

    response = {
        "executive_summary": (
            "Payment outcomes weakened and warrant review."
        ),
        "insights": [
            {
                "metric_id": "weekly.payment_success_rate",
                "text": (
                    "Review the payment failure pattern before "
                    "changing collection policy."
                ),
            }
        ],
    }

    assert validate_commentary(response, registry) == response


def test_unsupported_directional_retention_claim_currently_passes():
    """
    Characterization test documenting a current limitation.

    The validator checks structure, metric references and numerical
    language. It does not verify whether a directional claim is
    supported by the underlying metric trend.

    Therefore, this claim currently passes validation.
    """

    registry = {
        "retention.M3": {
            "value": 45.0,
            "retained_customers": 45,
            "eligible_customers": 100,
        }
    }

    response = {
        "executive_summary": "Retention improved.",
        "insights": [
            {
                "metric_id": "retention.M3",
                "text": "Retention improved.",
            }
        ],
    }

    assert validate_commentary(response, registry) == response


@pytest.mark.parametrize(
    "text",
    [
        "Success rate is 80%.",
        "Collections rose by 1200.",
        "M3 improved in 2026.",
    ],
)
def test_numeric_claims_are_rejected(text):
    registry = {
        "retention.M3": {"value": 50.0}
    }

    response = {
        "executive_summary": text,
        "insights": [],
    }

    with pytest.raises(CommentaryValidationError):
        validate_commentary(response, registry)


def test_unknown_metric_reference_is_rejected():
    registry = {
        "retention.M3": {"value": 50.0}
    }

    response = {
        "executive_summary": "Retention needs review.",
        "insights": [
            {
                "metric_id": "retention.M6",
                "text": "Review the cohort pattern.",
            }
        ],
    }

    with pytest.raises(CommentaryValidationError):
        validate_commentary(response, registry)


def test_provider_failure_is_non_blocking():
    def failing_provider(_payload):
        raise TimeoutError("provider timed out")

    result = generate_commentary(
        {"retention.M3": {"value": 50}},
        provider=failing_provider,
        provider_id="test-provider-v1",
    )

    assert result["status"] == "unavailable"
    assert result["insights"] == []


def test_invalid_provider_output_falls_back_safely():
    result = generate_commentary(
        {"retention.M3": {"value": 50}},
        provider=lambda _payload: {
            "executive_summary": "Retention is 50%.",
            "insights": [],
        },
        provider_id="test-provider-v1",
    )

    assert result["status"] == "unavailable"


def test_disabled_commentary_and_deterministic_report():
    registry = {
        "weekly.new_rental_starts": {
            "value": 12,
            "period": "2026-10-05",
        }
    }

    commentary = generate_commentary(registry)
    report = render_weekly_summary(registry, commentary)

    assert commentary["status"] == "disabled"
    assert "12" in report
    assert "AI commentary was not enabled" in report
