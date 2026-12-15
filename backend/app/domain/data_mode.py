"""Rules that keep synthetic and public data workflows separate."""

from typing import Final


class DataModePolicyError(ValueError):
    """Raised when a workflow crosses the synthetic/public boundary."""


_SYNTHETIC_WORKFLOWS: Final = frozenset(
    {
        "client_import",
        "coverage",
        "card",
        "comparison",
        "bundle",
        "report",
        "export",
        "ai_evaluation",
        "snapshot_revision",
    }
)


def assert_workflow_data_mode(data_mode: str, workflow: str) -> None:
    """Validate that the requested workflow is allowed for a data mode."""
    if data_mode not in {"synthetic", "public"}:
        raise DataModePolicyError(f"Unsupported data mode: {data_mode}")
    if workflow == "public_read":
        if data_mode != "public":
            raise DataModePolicyError("Public facts must be read in public mode")
        return
    if workflow not in _SYNTHETIC_WORKFLOWS:
        raise DataModePolicyError(f"Unsupported workflow: {workflow}")
    if data_mode != "synthetic":
        raise DataModePolicyError(f"{workflow} is only available for synthetic data")


def assert_same_data_mode(source_mode: str, target_mode: str) -> None:
    """Reject a relationship whose source and target belong to different modes."""
    if source_mode not in {"synthetic", "public"} or target_mode not in {"synthetic", "public"}:
        raise DataModePolicyError("Data mode must be synthetic or public")
    if source_mode != target_mode:
        raise DataModePolicyError("Source and target data modes must match")


def is_valid_synthetic_inn(value: str | None) -> bool:
    """Validate a synthetic organization INN without treating it as a real identifier."""
    if value is None:
        return False
    if len(value) != 15 or not value.startswith("DEMO-"):
        return False
    digits = value[5:]
    if not digits.isdigit():
        return False
    weights = (2, 4, 10, 3, 5, 9, 4, 6, 8)
    checksum = (sum(int(digit) * weight for digit, weight in zip(digits[:9], weights, strict=True)) % 11) % 10
    return checksum == int(digits[9])
