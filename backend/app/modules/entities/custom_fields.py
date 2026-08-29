from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import TenantContext
from app.models import CustomField


def _is_valid_value(field: CustomField, value: Any) -> bool:
    if value is None:
        return not field.required
    if field.field_type == "text":
        return isinstance(value, str)
    if field.field_type == "number":
        return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)
    if field.field_type == "boolean":
        return isinstance(value, bool)
    if field.field_type in {"date", "datetime"}:
        if not isinstance(value, str):
            return False
        try:
            (date.fromisoformat if field.field_type == "date" else datetime.fromisoformat)(value)
        except ValueError:
            return False
        return True
    options = field.config.get("options", [])
    if field.field_type == "select":
        return isinstance(value, str) and value in options
    if field.field_type == "multi_select":
        return (
            isinstance(value, list)
            and all(isinstance(item, str) for item in value)
            and set(value) <= set(options)
        )
    return False


async def validate_custom_data(
    session: AsyncSession,
    tenant: TenantContext,
    entity_type: str,
    custom_data: dict[str, Any],
) -> None:
    definitions = list(
        (
            await session.execute(
                select(CustomField).where(
                    CustomField.organization_id == tenant.organization_id,
                    CustomField.entity_type == entity_type,
                    CustomField.active.is_(True),
                )
            )
        ).scalars()
    )
    definitions_by_key = {field.key: field for field in definitions}
    unknown = set(custom_data) - definitions_by_key.keys()
    if unknown:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Unknown custom fields: {sorted(unknown)}",
        )
    missing = {
        field.key for field in definitions if field.required and field.key not in custom_data
    }
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Required custom fields are missing: {sorted(missing)}",
        )
    invalid = [
        key
        for key, value in custom_data.items()
        if not _is_valid_value(definitions_by_key[key], value)
    ]
    if invalid:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Invalid custom field values: {sorted(invalid)}",
        )
