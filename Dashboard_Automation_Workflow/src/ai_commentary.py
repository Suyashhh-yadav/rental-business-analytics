"""Guarded AI commentary over deterministic, QA-approved analytics.

The module deliberately has no provider dependency. A provider is an injected
callable accepting a JSON-serializable payload and returning a dictionary. The
AI is restricted to qualitative commentary: numeric claims are rendered only
by deterministic report code from the metric registry.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

Provider = Callable[[dict[str, Any]], dict[str, Any]]
_ALLOWED_TOP_LEVEL = {"executive_summary", "insights"}
_ALLOWED_INSIGHT_KEYS = {"metric_id", "text"}
_NUMBER_PATTERN = re.compile(r"(?<![A-Za-z])[-+]?\d+(?:[.,]\d+)?%?(?![A-Za-z])")
_NUMBER_WORD_PATTERN = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|"
    r"twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|"
    r"million|billion|first|second|third|fourth|fifth|once|twice)\b",
    re.IGNORECASE,
)


class CommentaryValidationError(ValueError):
    """Raised when provider output violates the commentary contract."""


def build_metric_registry(weekly_kpis, retention_pooled) -> dict[str, Any]:
    """Build a compact, deterministic allowlist from pipeline result tables."""
    registry: dict[str, Any] = {}
    if weekly_kpis is not None and not weekly_kpis.empty:
        latest = weekly_kpis.sort_index().iloc[-1]
        week_start = weekly_kpis.sort_index().index[-1]
        for column in (
            "new_rental_starts", "successful_collections", "payment_success_rate",
            "payment_attempts", "successful_attempts",
        ):
            if column in latest.index:
                value = latest[column]
                missing_value = value is None or _is_nan(value)
                zero_when_missing = column in {
                    "new_rental_starts", "successful_collections",
                    "payment_attempts", "successful_attempts",
                }
                registry[f"weekly.{column}"] = {
                    "value": 0 if missing_value and zero_when_missing else (
                        None if missing_value else _python_scalar(value)
                    ),
                    "period": str(week_start.date() if hasattr(week_start, "date") else week_start),
                }
    if retention_pooled is not None and not retention_pooled.empty:
        for row in retention_pooled.to_dict(orient="records"):
            metric = str(row["metric"])
            registry[f"retention.{metric}"] = {
                "value": _python_scalar(row.get("retention_pct")),
                "retained_customers": _python_scalar(row.get("retained_customers")),
                "eligible_customers": _python_scalar(row.get("eligible_customers")),
            }
    return registry


def _is_nan(value: Any) -> bool:
    if value is None or type(value).__name__ in {"NAType", "NaTType"}:
        return True
    try:
        return bool(value != value)
    except (TypeError, ValueError):
        return False


def _python_scalar(value: Any) -> Any:
    if hasattr(value, "item"):
        value = value.item()
    if _is_nan(value):
        return None
    return value


def build_commentary_prompt(metric_registry: dict[str, Any]) -> dict[str, Any]:
    """Return the provider payload; only the supplied metrics may be discussed."""
    return {
        "task": "Write concise qualitative commentary for a weekly business analytics report.",
        "metric_registry": metric_registry,
        "output_schema": {
            "executive_summary": "string, maximum 400 characters, no numeric claims",
            "insights": [
                {"metric_id": "an exact key from metric_registry", "text": "string, maximum 240 characters, no numeric claims"}
            ],
        },
        "constraints": [
            "Do not calculate, estimate, infer, or invent metrics.",
            "Do not include digits, percentages, currency amounts, dates, or numeric claims in prose.",
            "Every insight must reference one supplied metric_id.",
            "Do not claim causation from correlation or recommend actions unsupported by the metrics.",
            "If evidence is insufficient, state that the result needs investigation.",
            "Return JSON only, matching output_schema exactly.",
        ],
    }


def validate_commentary(response: dict[str, Any], metric_registry: dict[str, Any]) -> dict[str, Any]:
    """Validate schema, references and prose before any commentary is retained."""
    if not isinstance(response, dict) or set(response) != _ALLOWED_TOP_LEVEL:
        raise CommentaryValidationError("Commentary must contain exactly executive_summary and insights.")
    summary = response["executive_summary"]
    insights = response["insights"]
    if not isinstance(summary, str) or len(summary.strip()) > 400:
        raise CommentaryValidationError("executive_summary must be a string of at most 400 characters.")
    if not isinstance(insights, list) or len(insights) > 8:
        raise CommentaryValidationError("insights must be a list containing at most eight items.")

    def validate_prose(text: Any, field: str, limit: int) -> str:
        if not isinstance(text, str) or not text.strip() or len(text.strip()) > limit:
            raise CommentaryValidationError(f"{field} must be non-empty and at most {limit} characters.")
        if _NUMBER_PATTERN.search(text) or _NUMBER_WORD_PATTERN.search(text):
            raise CommentaryValidationError(f"{field} contains a numeric claim; numbers must come from deterministic report rendering.")
        return text.strip()

    clean_summary = validate_prose(summary, "executive_summary", 400)
    clean_insights = []
    seen = set()
    for index, item in enumerate(insights):
        if not isinstance(item, dict) or set(item) != _ALLOWED_INSIGHT_KEYS:
            raise CommentaryValidationError(f"insights[{index}] has an invalid schema.")
        metric_id = item["metric_id"]
        if metric_id not in metric_registry:
            raise CommentaryValidationError(f"insights[{index}] references an unknown metric_id.")
        if metric_id in seen:
            raise CommentaryValidationError(f"Duplicate insight for metric_id: {metric_id}")
        seen.add(metric_id)
        clean_insights.append({
            "metric_id": metric_id,
            "text": validate_prose(item["text"], f"insights[{index}].text", 240),
        })
    return {"executive_summary": clean_summary, "insights": clean_insights}


def generate_commentary(
    metric_registry: dict[str, Any],
    *,
    provider: Provider | None = None,
    provider_id: str = "disabled",
) -> dict[str, Any]:
    """Generate validated qualitative commentary, failing open to deterministic reporting.

    Provider errors or invalid output are recorded as a non-blocking status. They
    never alter metrics and never block publication of deterministic outputs.
    """
    if provider is None:
        return {
            "commentary_version": 1, "status": "disabled", "provider_id": "disabled",
            "executive_summary": None, "insights": [],
        }
    try:
        raw = provider(build_commentary_prompt(metric_registry))
        clean = validate_commentary(raw, metric_registry)
        return {
            "commentary_version": 1, "status": "generated", "provider_id": provider_id,
            **clean,
        }
    except Exception as exc:  # AI is optional; preserve deterministic pipeline availability.
        return {
            "commentary_version": 1, "status": "unavailable", "provider_id": provider_id,
            "executive_summary": None, "insights": [],
            "error_type": type(exc).__name__,
            "error_message": "Provider failed or returned commentary that did not pass validation.",
        }


def render_weekly_summary(metric_registry: dict[str, Any], commentary: dict[str, Any]) -> str:
    """Render trusted numeric values deterministically; AI supplies prose only."""
    lines = ["# Rental Business Analytics Weekly Analytics Summary", "", "## Validated metrics", "", "| Metric | Period / cohort | Value |", "|---|---|---:|"]
    for metric_id, details in metric_registry.items():
        value = details.get("value")
        if value is None:
            display = "N/A"
        elif metric_id.endswith("successful_collections"):
            display = f"₹{float(value):,.2f}"
        elif metric_id.endswith("payment_success_rate") or metric_id.startswith("retention."):
            display = f"{float(value):.2f}%"
        else:
            display = f"{value:,}" if isinstance(value, (int, float)) else str(value)
        period = details.get("period", "")
        lines.append(f"| `{metric_id}` | {period} | {display} |")
    lines.extend(["", "## AI commentary", ""])
    status = commentary.get("status", "unknown")
    lines.append(f"Commentary status: **{status}**")
    if status == "generated":
        lines.extend(["", commentary["executive_summary"], ""])
        for insight in commentary["insights"]:
            lines.append(f"- **{insight['metric_id']}** — {insight['text']}")
    elif status == "disabled":
        lines.append("AI commentary was not enabled. Validated metrics are available above.")
    else:
        lines.append("AI commentary was unavailable or failed validation. Deterministic metrics remain valid and publishable.")
    lines.extend(["", "_All numeric values above are rendered from deterministic pipeline outputs. AI-generated prose contains no numeric claims._", ""])
    return "\n".join(lines)
