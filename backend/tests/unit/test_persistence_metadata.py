from sqlalchemy import ForeignKeyConstraint, UniqueConstraint

from app.persistence.models import Base


def test_initial_schema_registers_all_domain_tables() -> None:
    expected = {
        "data_package_versions",
        "data_sources",
        "source_observations",
        "synthetic_clients",
        "client_snapshot_profiles",
        "data_snapshots",
        "products",
        "client_product_states",
        "evidence_items",
        "public_organizations",
        "public_evidence_items",
        "import_previews",
        "import_reports",
        "analysis_runs",
        "evidence_cards",
        "card_feedback",
        "bundle_analyses",
        "comparison_results",
        "report_artifacts",
        "system_events",
        "ai_experiments",
    }

    assert expected <= set(Base.metadata.tables)


def test_schema_has_required_uniqueness_and_mode_bound_foreign_keys() -> None:
    expected_unique = {
        "synthetic_clients": {("source_client_id",)},
        "data_snapshots": {("snapshot_date", "version")},
        "client_snapshot_profiles": {("snapshot_id", "client_id")},
        "client_product_states": {("profile_id", "product_id")},
        "products": {("code",)},
    }
    for table_name, expected_sets in expected_unique.items():
        constraints = Base.metadata.tables[table_name].constraints
        actual_sets = {
            tuple(column.name for column in constraint.columns)
            for constraint in constraints
            if isinstance(constraint, UniqueConstraint)
        }
        assert expected_sets <= actual_sets

    for table_name in ("evidence_items", "public_evidence_items", "product_context_items"):
        table = Base.metadata.tables[table_name]
        assert any(
            isinstance(constraint, ForeignKeyConstraint)
            and {element.parent.name for element in constraint.elements}
            >= {"source_observation_id", "data_mode"}
            for constraint in table.constraints
        )
