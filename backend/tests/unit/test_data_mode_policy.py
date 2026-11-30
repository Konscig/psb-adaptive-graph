import pytest

from app.domain.data_mode import (
    DataModePolicyError,
    assert_same_data_mode,
    assert_workflow_data_mode,
    is_valid_synthetic_inn,
)


@pytest.mark.parametrize(
    "workflow",
    ["client_import", "coverage", "card", "comparison", "bundle", "report", "export", "ai_evaluation"],
)
def test_public_mode_cannot_enter_synthetic_workflows(workflow: str) -> None:
    with pytest.raises(DataModePolicyError):
        assert_workflow_data_mode("public", workflow)


def test_public_facts_can_be_read_in_public_mode() -> None:
    assert_workflow_data_mode("public", "public_read") is None


def test_synthetic_mode_can_enter_card_workflow() -> None:
    assert_workflow_data_mode("synthetic", "card") is None


def test_sources_and_targets_must_have_the_same_mode() -> None:
    with pytest.raises(DataModePolicyError):
        assert_same_data_mode("public", "synthetic")


def test_matching_modes_are_accepted() -> None:
    assert_same_data_mode("synthetic", "synthetic") is None


def test_synthetic_inn_requires_prefix_ten_digits_and_checksum() -> None:
    assert is_valid_synthetic_inn("DEMO-0000000000")
    assert not is_valid_synthetic_inn("DEMO-0000000001")
    assert not is_valid_synthetic_inn("7701234567")
