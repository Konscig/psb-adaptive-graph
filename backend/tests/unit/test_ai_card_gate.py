from app.services.ai_result_gate import make_ai_card_result


def approved_evaluation() -> dict:
    return {
        "decision": "accepted",
        "criterion_presented": True,
        "baseline": {
            "completeness": 0.5,
            "attribution_accuracy": 1.0,
        },
        "candidate": {
            "completeness": 1.0,
            "attribution_accuracy": 1.0,
            "unsupported_claims": 0,
            "case_count": 2,
            "evaluated_case_count": 2,
        },
    }


def test_approved_synthetic_result_is_separate_and_cites_exact_excerpt():
    result = make_ai_card_result(
        evaluation=approved_evaluation(),
        data_mode="synthetic",
        model_version="qwen3:4b@sha256:abc",
        claim={"kind": "employee_count", "value": 125, "excerpt": "125 сотрудников"},
        source_note="DEMO-001: 125 сотрудников в штате.",
    )

    assert result == {
        "kind": "employee_count",
        "value": 125,
        "model_version": "qwen3:4b@sha256:abc",
        "exact_excerpt": "125 сотрудников",
        "evidence_status": "ai_unverified",
    }


def test_rejected_or_incomplete_evaluation_keeps_non_ai_card_path():
    for evaluation in (
        {**approved_evaluation(), "decision": "rejected"},
        {"decision": "accepted", "criterion_presented": True, "candidate": {"completeness": 1.0}},
        {**approved_evaluation(), "criterion_presented": False},
    ):
        assert make_ai_card_result(
            evaluation=evaluation,
            data_mode="synthetic",
            model_version="qwen3:4b",
            claim={"kind": "employee_count", "value": 125, "excerpt": "125 сотрудников"},
            source_note="125 сотрудников",
        ) is None


def test_public_or_unattributed_results_never_enter_a_card():
    common = {
        "evaluation": approved_evaluation(),
        "model_version": "qwen3:4b",
        "claim": {"kind": "employee_count", "value": 125, "excerpt": "125 сотрудников"},
        "source_note": "125 сотрудников",
    }
    assert make_ai_card_result(**common, data_mode="public") is None
    assert make_ai_card_result(**{**common, "data_mode": "synthetic", "model_version": ""}) is None
    assert make_ai_card_result(
        **{**common, "claim": {"kind": "employee_count", "value": 125, "excerpt": "численность 125"}},
        data_mode="synthetic",
    ) is None


def test_spelled_out_russian_employee_count_must_match_the_exact_excerpt():
    common = {
        "evaluation": approved_evaluation(),
        "data_mode": "synthetic",
        "model_version": "qwen3:4b@sha256:abc",
        "source_note": "DEMO-106: команда насчитывает девятнадцать человек.",
    }

    assert make_ai_card_result(
        **common,
        claim={
            "kind": "employee_count",
            "value": 19,
            "excerpt": "команда насчитывает девятнадцать человек",
        },
    ) is not None
    assert make_ai_card_result(
        **common,
        claim={
            "kind": "employee_count",
            "value": 18,
            "excerpt": "команда насчитывает девятнадцать человек",
        },
    ) is None
