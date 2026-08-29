from sqlalchemy import Select, select

from app.models import Lead


def test_tenant_query_contains_organization_predicate() -> None:
    stmt: Select = select(Lead).where(
        Lead.organization_id == "00000000-0000-0000-0000-000000000001"
    )
    assert "organization_id" in str(stmt)
