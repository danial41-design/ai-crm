"""Semantic fact storage and the fact-gap check.

A strategy step is not a question. The autopilot asks a client something only when
an explicit :class:`~app.modules.pipelines.stage_config.RequiredField` is still
unresolved for this lead -- this module is the only place that decides "unresolved".
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SemanticFact
from app.modules.pipelines.stage_config import FactScope, RequiredField, StageConfig


@dataclass(frozen=True, slots=True)
class LearnedFact:
    scope: FactScope
    key: str
    value: str
    confidence: float
    source: str  # "explicit" | "inferred"


def _subject_id(
    scope: FactScope, *, organization_id: UUID, contact_id: UUID | None, lead_id: UUID
) -> UUID:
    if scope == FactScope.LEAD:
        return lead_id
    if scope == FactScope.CONTACT:
        if contact_id is None:
            # No contact is attached to this lead yet; the fact has nowhere durable
            # to live, so it is kept lead-scoped for this turn rather than dropped.
            return lead_id
        return contact_id
    return organization_id


async def load(
    session: AsyncSession, organization_id: UUID, *, contact_id: UUID | None, lead_id: UUID
) -> dict[tuple[str, str], SemanticFact]:
    """Every fact visible to this lead: its own, its contact's, its organization's."""
    subject_ids = {lead_id, organization_id} | ({contact_id} if contact_id else set())
    rows = (
        await session.execute(
            select(SemanticFact).where(
                SemanticFact.organization_id == organization_id,
                SemanticFact.subject_id.in_(subject_ids),
            )
        )
    ).scalars()
    return {(row.scope, row.fact_key): row for row in rows}


async def upsert(
    session: AsyncSession,
    organization_id: UUID,
    *,
    contact_id: UUID | None,
    lead_id: UUID,
    fact: LearnedFact,
) -> None:
    """Write the current value for one fact. A later value always wins outright:
    there is no confidence-weighted merge, since a stale higher-confidence guess
    must not outrank what the client just said."""
    subject_id = _subject_id(
        fact.scope, organization_id=organization_id, contact_id=contact_id, lead_id=lead_id
    )
    values = {
        "organization_id": organization_id,
        "scope": fact.scope.value,
        "subject_id": subject_id,
        "fact_key": fact.key,
        "value": fact.value,
        "confidence": fact.confidence,
        "source": fact.source,
    }
    dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
    insert = pg_insert if dialect == "postgresql" else sqlite_insert
    statement = insert(SemanticFact).values(**values)
    statement = statement.on_conflict_do_update(
        index_elements=["organization_id", "scope", "subject_id", "fact_key"],
        set_={"value": fact.value, "confidence": fact.confidence, "source": fact.source},
    )
    await session.execute(statement)


def resolved(requirement: RequiredField, known: dict[tuple[str, str], SemanticFact]) -> bool:
    row = known.get((requirement.scope.value, requirement.key))
    if row is None:
        return False
    if row.source == "explicit":
        return True
    return requirement.accept_inferred and row.confidence >= requirement.min_confidence


def next_question(
    config: StageConfig,
    known: dict[tuple[str, str], SemanticFact],
    already_asked: list[str],
) -> RequiredField | None:
    """The single most urgent still-open question, or ``None`` when nothing is owed.

    Never re-asks a ``question_key`` already asked this stage, even if the fact is
    still unresolved: a client who did not answer is not interrogated again.
    """
    asked = set(already_asked)
    for requirement in config.askable_fields():
        if requirement.question_key in asked:
            continue
        if resolved(requirement, known):
            continue
        return requirement
    return None


def all_required_resolved(config: StageConfig, known: dict[tuple[str, str], SemanticFact]) -> bool:
    return all(resolved(requirement, known) for requirement in config.required_fields)
