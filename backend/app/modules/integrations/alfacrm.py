"""One-way, idempotent migration from AlfaCRM v2api.

The API key is deliberately transient. Source rows are retained losslessly in
ExternalImportRecord. Alfa-only tenants read typed Alfa customer/lead views;
the established native Contact/Lead projection is reserved for non-Alfa and
hybrid tenants. Operational education records keep their native projections.
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, time
from time import monotonic
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import ActorContext
from app.models import (
    AlfaCRMImportJob,
    Company,
    Contact,
    ExternalImportRecord,
    Integration,
    Lead,
    Lesson,
    Organization,
    Pipeline,
    PipelineStage,
)
from app.modules.automations.principal import PrincipalUnavailable, resolve_principal
from app.modules.finance.service import project_alfacrm_record
from app.modules.integrations.schemas import AlfaCRMImportJobOut, AlfaCRMImportRequest
from app.modules.organizations.schemas import read_workspace_profile
from app.modules.passes.service import project_alfacrm_record as project_alfacrm_pass_record
from app.modules.teachers.models import Teacher, TeacherContact
from app.shared.audit import add_audit

PROVIDER = "alfacrm"
RUNNING_STATUSES = {"QUEUED", "RUNNING"}
TEACHER_SCHEDULE_COLORS = (
    "#0071E3",
    "#34A853",
    "#7C3AED",
    "#EF6C00",
    "#D92D78",
    "#129E9E",
)
ProgressCallback = Callable[[int, int, str, dict[str, int], list[str]], Awaitable[None]]
PageCallback = Callable[[int, int | None], Awaitable[None]]
_HOST = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
# Endpoints that can be read as ordinary paginated collections. Entities that
# need a customer/group parameter are deliberately handled separately below.
_COLLECTION_ENDPOINTS: tuple[tuple[str, str], ...] = (
    ("location", "location/index"),
    ("room", "room/index"),
    ("customer-reject", "customer-reject/index"),
    ("lead-reject", "lead-reject/index"),
    ("subject", "subject/index"),
    ("study-status", "study-status/index"),
    ("lead-status", "lead-status/index"),
    ("lead-source", "lead-source/index"),
    ("pipeline", "pipeline/index"),
    ("lesson-type", "lesson-type/index"),
    ("tariff", "tariff/index"),
    ("pay-account", "pay-account/index"),
    ("pay-type", "pay-type/index"),
    ("pay-item", "pay-item/index"),
    ("pay-item-category", "pay-item-category/index"),
    ("group", "group/index"),
    ("teacher", "teacher/index"),
    ("teacher-rate", "teacher/teacher-rate"),
    ("teacher-working-hour", "teacher/working-hour"),
    ("user", "user/index"),
    ("regular-lesson", "regular-lesson/index"),
    ("pay", "pay/index"),
    ("discount", "discount/index"),
    ("task", "task/index"),
    ("communication", "communication/index"),
    ("sms-message", "sms-message"),
    ("mail-message", "mail-message"),
    ("phone-call", "phone-call"),
)
# `log/index` is deliberately excluded from the operational import. It is a
# high-volume AlfaCRM audit trail (including old file and post revisions), not
# business data required by IFlowCRM. If archival history is ever needed, it
# must be transferred by a separate, date-limited archive job.


async def _public_hostname(hostname: str) -> str:
    if not _HOST.fullmatch(hostname):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Укажите hostname АльфаCRM без пути, например school.s20.online",
        )
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, hostname, 443, type=socket.SOCK_STREAM)
    except OSError:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "Hostname АльфаCRM не найден"
        ) from None
    for info in infos:
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Разрешены только публичные серверы АльфаCRM"
            )
    return hostname


class AlfaClient:
    def __init__(self, hostname: str, email: str, api_key: str):
        self.base = f"https://{hostname}/v2api"
        self.email = email
        self.api_key = api_key
        self.token = ""
        self._last_request = 0.0
        self.http = httpx.AsyncClient(
            timeout=45,
            follow_redirects=False,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )

    async def close(self) -> None:
        await self.http.aclose()

    async def _post(
        self, path: str, payload: dict[str, Any], *, auth: bool = True, retried_auth: bool = False
    ) -> dict[str, Any]:
        wait = 0.21 - (monotonic() - self._last_request)
        if wait > 0:
            await asyncio.sleep(wait)
        headers = {"X-ALFACRM-TOKEN": self.token} if auth else {}
        try:
            response = await self.http.post(
                f"{self.base}/{path.lstrip('/')}", json=payload, headers=headers
            )
        except httpx.HTTPError as exc:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, f"АльфаCRM недоступна: {type(exc).__name__}"
            ) from None
        finally:
            self._last_request = monotonic()
        if response.status_code == 401 and auth and not retried_auth:
            await self.login()
            return await self._post(path, payload, retried_auth=True)
        if response.status_code != 200:
            try:
                body = response.json()
                message = str(body.get("message") or body.get("name") or "ошибка API")
            except ValueError:
                message = "ошибка API"
            raise RuntimeError(f"HTTP {response.status_code}: {message[:240]}")
        try:
            value = response.json()
        except ValueError:
            raise RuntimeError("АльфаCRM вернула не JSON") from None
        if not isinstance(value, dict):
            raise RuntimeError("АльфаCRM вернула неожиданный формат")
        return value

    async def login(self) -> None:
        try:
            data = await self._post(
                "auth/login", {"email": self.email, "api_key": self.api_key}, auth=False
            )
        except RuntimeError as exc:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, f"Не удалось войти в АльфаCRM: {exc}"
            ) from None
        self.token = str(data.get("token") or "")
        if not self.token:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "АльфаCRM не вернула токен. Проверьте e-mail, API-ключ и право v2api",
            )

    async def all(
        self,
        path: str,
        filters: dict[str, Any] | None = None,
        *,
        on_page: PageCallback | None = None,
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for page in range(500):
            data = await self._post(path, {**(filters or {}), "page": page, "pageSize": 500})
            # Most v2api installations return {items, total}. Some older
            # installations wrap that page in {data: {...}} or {result: {...}}.
            # Treating those variants as an empty list made a valid login look
            # like an account without any branches.
            payload: dict[str, Any] = data
            for wrapper in ("data", "result"):
                candidate = data.get(wrapper)
                if isinstance(candidate, dict) and isinstance(candidate.get("items"), list):
                    payload = candidate
                    break

            items = payload.get("items") or []
            if not isinstance(items, list):
                raise RuntimeError("поле items имеет неверный формат")
            result.extend(item for item in items if isinstance(item, dict))
            raw_total = payload.get("total")
            total = int(raw_total) if raw_total is not None else None
            if on_page is not None:
                await on_page(page + 1, total)
            if (
                not items
                or (total is not None and len(result) >= total)
                or (total is None and len(items) < 500)
            ):
                break
        return result


def _id(value: Any) -> str:
    return "" if value is None else str(value)


def _ids(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [
        _id(item.get("id") if isinstance(item, dict) else item)
        for item in value
        if _id(item.get("id") if isinstance(item, dict) else item)
    ]


def _phone(value: Any) -> str | None:
    candidates = value if isinstance(value, list) else [value]
    for item in candidates:
        raw = item.get("phone") or item.get("value") if isinstance(item, dict) else item
        digits = re.sub(r"\D", "", str(raw or ""))
        if 10 <= len(digits) <= 15:
            return digits
    return None


def _email(value: Any) -> str | None:
    """Return one usable e-mail from AlphaCRM's string/list/object variants."""
    candidates = value if isinstance(value, list) else [value]
    for item in candidates:
        raw = item.get("email") or item.get("value") if isinstance(item, dict) else item
        address = str(raw or "").strip()
        if "@" in address and " " not in address:
            return address[:320]
    return None


def _date(value: Any) -> date | None:
    raw = str(value or "").strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%Y.%m.%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            pass
    return None


def _time(value: Any, fallback: time) -> time:
    # AlfaCRM returns either "18:00", an ISO timestamp, or a SQL-style
    # timestamp such as "2026-09-08 18:00:01". Taking the first five
    # characters turns the latter into "2026-" and silently collapses a whole
    # day to the fallback 09:00–10:00.
    match = re.search(r"(\d{1,2}:\d{2})(?::\d{2})?", str(value or ""))
    raw = match.group(1) if match else ""
    try:
        return datetime.strptime(raw, "%H:%M").time()
    except ValueError:
        return fallback


async def _record(
    session: AsyncSession,
    org_id,
    entity: str,
    branch: str,
    item: dict[str, Any],
    *,
    external_id: str | None = None,
) -> ExternalImportRecord | None:
    external_id = external_id or _id(item.get("id"))
    if not external_id:
        return None
    row = await session.scalar(
        select(ExternalImportRecord).where(
            ExternalImportRecord.organization_id == org_id,
            ExternalImportRecord.provider == PROVIDER,
            ExternalImportRecord.entity_type == entity,
            ExternalImportRecord.branch_external_id == branch,
            ExternalImportRecord.external_id == external_id,
        )
    )
    if row is None:
        row = ExternalImportRecord(
            organization_id=org_id,
            provider=PROVIDER,
            entity_type=entity,
            branch_external_id=branch,
            external_id=external_id,
        )
        session.add(row)
    previous = (row.data or {}) if isinstance(row.data, dict) else {}
    previous_meta = previous.get("_iflow", {})
    local_meta = previous.get("_local", {})
    row.data = {"source": item, "_iflow": previous_meta, "_local": local_meta}
    return row


def _merge_items(target: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> None:
    """Append source rows while collapsing repeated API pages/status queries by id."""

    existing = {_id(item.get("id")) for item in target}
    for item in incoming:
        item_id = _id(item.get("id"))
        if not item_id or item_id not in existing:
            target.append(item)
            existing.add(item_id)


async def _collect(
    client: AlfaClient,
    branch: str,
    entity: str,
    path: str,
    errors: list[str],
    filters: dict[str, Any] | None = None,
    on_page: PageCallback | None = None,
) -> list[dict[str, Any]]:
    try:
        return await client.all(f"{branch}/{path}", filters, on_page=on_page)
    except (RuntimeError, HTTPException) as exc:
        message = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
        errors.append(f"Филиал {branch}, {entity}: {message}")
        return []


async def _collect_customer_communications(
    client: AlfaClient,
    branch: str,
    customers: list[dict[str, Any]],
    errors: list[str],
) -> list[dict[str, Any]]:
    """Read comments from every customer card in a branch.

    AlfaCRM does not provide a branch-wide communication feed: its endpoint
    requires both ``class=Customer`` and ``related_id``.  Calling it without
    those parameters yields HTTP 400, while ``lesson-status/index`` simply
    does not exist in v2api.
    """
    result: list[dict[str, Any]] = []
    for customer in customers:
        customer_id = _id(customer.get("id"))
        if not customer_id:
            continue
        query = urlencode({"class": "Customer", "related_id": customer_id})
        try:
            _merge_items(
                result,
                await client.all(f"{branch}/communication/index?{query}"),
            )
        except (RuntimeError, HTTPException) as exc:
            message = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
            errors.append(f"Филиал {branch}, коммуникации клиента {customer_id}: {message}")
    return result


async def _commit_section(session: AsyncSession, errors: list[str], section: str) -> bool:
    """Persist one import section without letting a later section undo it."""
    try:
        await session.commit()
    except SQLAlchemyError as exc:
        await session.rollback()
        errors.append(f"Раздел {section} не сохранён: {type(exc).__name__}")
        return False
    return True


async def _first_pipeline(session: AsyncSession, org_id) -> tuple[Pipeline, PipelineStage] | None:
    pipeline = await session.scalar(
        select(Pipeline)
        .where(Pipeline.organization_id == org_id, Pipeline.entity_type == "lead")
        .order_by(Pipeline.created_at)
    )
    if pipeline is None:
        return None
    stage = await session.scalar(
        select(PipelineStage)
        .where(PipelineStage.organization_id == org_id, PipelineStage.pipeline_id == pipeline.id)
        .order_by(PipelineStage.position)
    )
    return (pipeline, stage) if stage else None


async def _project_customer(
    session: AsyncSession,
    actor: ActorContext,
    branch: str,
    item: dict[str, Any],
    record: ExternalImportRecord | None,
    pipeline_pair,
) -> None:
    name = str(item.get("name") or item.get("fio") or f"Клиент AlfaCRM #{item.get('id')}").strip()
    phone = _phone(item.get("phone") or item.get("phones"))
    email = _email(item.get("email") or item.get("emails"))
    local_id = ((record.data or {}).get("_iflow") or {}).get("contact_id") if record else None
    contact = await session.get(Contact, local_id) if local_id else None
    if contact is not None and contact.organization_id != actor.organization_id:
        contact = None
    if contact is None and phone:
        contact = await session.scalar(
            select(Contact).where(
                Contact.organization_id == actor.organization_id, Contact.phone == phone
            )
        )
    if contact is None:
        contact = Contact(
            organization_id=actor.organization_id,
            first_name=name,
            last_name=None,
            phone=phone,
            whatsapp=phone,
            email=email,
            custom_data={},
        )
        session.add(contact)
        await session.flush()
    else:
        contact.first_name = name
        contact.phone = contact.phone or phone
        contact.whatsapp = contact.whatsapp or phone
        contact.email = contact.email or email
    custom = dict(contact.custom_data or {})
    alpha = dict(custom.get("alfacrm") or {})
    alpha[branch] = _id(item.get("id"))
    custom["alfacrm"] = alpha
    contact.custom_data = custom
    if int(item.get("legal_type") or 1) == 2:
        company_name = str(item.get("legal_name") or item.get("name") or "").strip()
        company = (
            await session.scalar(
                select(Company).where(
                    Company.organization_id == actor.organization_id, Company.name == company_name
                )
            )
            if company_name
            else None
        )
        if company is None and company_name:
            company = Company(
                organization_id=actor.organization_id,
                name=company_name,
                phone=phone,
                email=email,
                website=None,
                custom_data={
                    "alfacrm_branch_id": branch,
                    "alfacrm_customer_id": _id(item.get("id")),
                },
            )
            session.add(company)
            await session.flush()
        if company is not None:
            contact.company_id = company.id
    if record:
        record.data = {"source": item, "_iflow": {"contact_id": str(contact.id)}}
    if pipeline_pair:
        pipeline, stage = pipeline_pair
        exists = await session.scalar(
            select(Lead.id).where(
                Lead.organization_id == actor.organization_id, Lead.contact_id == contact.id
            )
        )
        if exists is None:
            session.add(
                Lead(
                    organization_id=actor.organization_id,
                    contact_id=contact.id,
                    pipeline_id=pipeline.id,
                    stage_id=stage.id,
                    title=name,
                    source="alfacrm",
                    status="OPEN",
                    custom_data={
                        "alfacrm_branch_id": branch,
                        "alfacrm_customer_id": _id(item.get("id")),
                    },
                    ai_paused=True,
                )
            )


def _teacher_text(value: Any, *, limit: int) -> str | None:
    """Flatten AlfaCRM's string/list/object field variants into one display value."""
    values = value if isinstance(value, list) else [value]
    parts: list[str] = []
    for item in values:
        if isinstance(item, dict):
            item = item.get("name") or item.get("title") or item.get("value")
        text = str(item or "").strip()
        if text and text not in parts:
            parts.append(text)
    result = ", ".join(parts)
    return result[:limit] or None


def _teacher_gender(value: Any) -> str | None:
    raw = str(value if value is not None else "").strip().lower()
    return {"0": "female", "1": "male", "2": "other"}.get(raw, raw[:16] or None)


def _teacher_color(item: dict[str, Any], external_id: str) -> str:
    """Return AlfaCRM's colour when available, otherwise a stable palette colour.

    The current AlfaCRM teacher endpoint does not return a colour, but some
    installations expose it under one of these names.  Falling back to a digest
    (rather than Python's randomized ``hash``) means the same teacher retains
    the same calendar colour after every import and process restart.
    """
    for key in ("color", "colour", "calendar_color", "schedule_color"):
        raw = str(item.get(key) or "").strip()
        if re.fullmatch(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?(?:[0-9a-fA-F]{2})?", raw):
            return raw.upper()
    index = int.from_bytes(
        hashlib.blake2s(external_id.encode("utf-8"), digest_size=2).digest(), "big"
    ) % len(TEACHER_SCHEDULE_COLORS)
    return TEACHER_SCHEDULE_COLORS[index]


async def _project_teacher(
    session: AsyncSession,
    organization_id: UUID,
    branch: str,
    item: dict[str, Any],
) -> bool:
    """Create one editable teacher from a retained AlfaCRM row.

    The source snapshot remains untouched in ``ExternalImportRecord``. Once an
    operator edits a native teacher, later imports only merge its branch access;
    they must not silently overwrite their name, contacts or notes.
    """
    external_id = _id(item.get("id"))
    if not external_id:
        return False
    teacher = await session.scalar(
        select(Teacher).where(
            Teacher.organization_id == organization_id,
            Teacher.external_source == PROVIDER,
            Teacher.external_id == external_id,
        )
    )
    branch_ids = _ids(item.get("branch_ids"))
    if branch and branch not in branch_ids:
        branch_ids.append(branch)
    if teacher is not None:
        teacher.branch_ids = list(dict.fromkeys([*(teacher.branch_ids or []), *branch_ids]))
        # Imported colours should fill a missing value only. A coordinator's
        # manual choice in IFlowCRM is authoritative and must survive sync.
        if not teacher.color:
            teacher.color = _teacher_color(item, external_id)
        return False

    name = str(item.get("name") or item.get("fio") or f"Педагог AlfaCRM #{external_id}").strip()
    teacher = Teacher(
        organization_id=organization_id,
        full_name=name[:240] or f"Педагог AlfaCRM #{external_id}",
        birth_date=_date(item.get("dob") or item.get("birth_date")),
        gender=_teacher_gender(item.get("gender")),
        qualification=_teacher_text(item.get("teacher-to-skill"), limit=240),
        avatar_url=_teacher_text(item.get("avatar_url"), limit=1000),
        hired_at=_date(item.get("e_date") or item.get("hired_at")),
        note=_teacher_text(item.get("note"), limit=4000),
        status="ACTIVE",
        color=_teacher_color(item, external_id),
        branch_ids=branch_ids,
        external_source=PROVIDER,
        external_id=external_id,
    )
    phone = _phone(item.get("phone") or item.get("phones"))
    email = _email(item.get("email") or item.get("emails"))
    if phone:
        teacher.contacts.append(
            TeacherContact(organization_id=organization_id, kind="mobile", value=phone, position=0)
        )
    if email:
        teacher.contacts.append(
            TeacherContact(
                organization_id=organization_id,
                kind="email",
                value=email,
                position=1 if phone else 0,
            )
        )
    session.add(teacher)
    return True


async def project_saved_teachers(session: AsyncSession, organization_id: UUID) -> int:
    """Backfill the native roster from a completed AlfaCRM import, idempotently."""
    rows = (
        await session.execute(
            select(ExternalImportRecord)
            .where(
                ExternalImportRecord.organization_id == organization_id,
                ExternalImportRecord.provider == PROVIDER,
                ExternalImportRecord.entity_type == "teacher",
            )
            .order_by(ExternalImportRecord.created_at)
        )
    ).scalars()
    created = 0
    for row in rows:
        source = (row.data or {}).get("source", {})
        if isinstance(source, dict) and await _project_teacher(
            session, organization_id, row.branch_external_id, source
        ):
            created += 1
    return created


async def _project_lesson(
    session: AsyncSession,
    actor: ActorContext,
    branch: str,
    item: dict[str, Any],
    dictionaries: dict[str, dict[str, str]],
) -> None:
    external_id = _id(item.get("id"))
    lesson_date = _date(item.get("date"))
    if not external_id or lesson_date is None:
        return
    lesson = await session.scalar(
        select(Lesson).where(
            Lesson.organization_id == actor.organization_id,
            Lesson.external_source == PROVIDER,
            Lesson.branch_external_id == branch,
            Lesson.external_id == external_id,
        )
    )
    if lesson is None:
        lesson = Lesson(
            organization_id=actor.organization_id,
            external_source=PROVIDER,
            branch_external_id=branch,
            external_id=external_id,
        )
        session.add(lesson)
    teacher_ids = _ids(item.get("teacher_ids"))
    group_ids = _ids(item.get("group_ids"))
    customer_ids = _ids(item.get("customer_ids"))
    subject_id = _id(item.get("subject_id"))
    room_id = _id(item.get("room_id"))
    lesson.name = str(
        item.get("name") or item.get("topic") or dictionaries["subject"].get(subject_id) or "Урок"
    )
    lesson.topic = item.get("topic")
    lesson.lesson_date = lesson_date
    lesson.time_from = _time(item.get("time_from"), time(9, 0))
    lesson.time_to = _time(item.get("time_to"), time(10, 0))
    lesson.status = dictionaries["lesson-status"].get(
        _id(item.get("status")), _id(item.get("status")) or "PLANNED"
    )
    lesson.subject_name = dictionaries["subject"].get(subject_id)
    lesson.room_name = dictionaries["room"].get(room_id)
    lesson.teacher_external_ids = teacher_ids
    lesson.group_external_ids = group_ids
    lesson.customer_external_ids = customer_ids
    lesson.teacher_names = [
        dictionaries["teacher"].get(value, f"#{value}") for value in teacher_ids
    ]
    lesson.group_names = [dictionaries["group"].get(value, f"#{value}") for value in group_ids]
    lesson.customer_names = [
        dictionaries["customer"].get(value, f"#{value}") for value in customer_ids
    ]
    lesson.note = item.get("note")
    lesson.raw_data = item


async def import_alfacrm(
    session: AsyncSession,
    actor: ActorContext,
    data: AlfaCRMImportRequest,
    *,
    on_progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    actor.require("integrations.create")
    actor.require("contacts.create")
    actor.require("calendar.create")
    hostname = await _public_hostname(data.hostname)
    client = AlfaClient(hostname, data.email, data.api_key.get_secret_value())
    counts: dict[str, int] = {}
    errors: list[str] = []
    branches: list[dict[str, Any]] = []
    completed = 0
    total = 0

    async def report(section: str) -> None:
        if on_progress is not None:
            await on_progress(completed, total, section, counts, errors)

    async def checkpoint(section: str) -> None:
        nonlocal completed
        await _commit_section(session, errors, section)
        completed += 1
        await report(section)

    try:
        await report("Подключаемся к АльфаCRM")
        await client.login()
        try:
            branches = await client.all("branch/index")
        except RuntimeError as exc:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY, f"Не удалось получить филиалы: {exc}"
            ) from None
        if not branches:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "АльфаCRM не вернула ни одного доступного филиала. "
                "У API-пользователя есть вход, но нет доступа к филиалам. "
                "В АльфаCRM выдайте этому пользователю доступ хотя бы к одному филиалу "
                "и право работы с v2api, затем повторите импорт.",
            )
        # Older browser bundles used Number("") for an empty input and sent
        # [0]. A branch ID is positive in AlfaCRM, therefore discard that
        # harmless legacy value server-side as well as in the current UI.
        selected = {str(value) for value in data.branch_ids if value > 0}
        if selected:
            available_ids = sorted(_id(item.get("id")) for item in branches)
            branches = [item for item in branches if _id(item.get("id")) in selected]
            if not branches:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "Ни один указанный ID филиала недоступен API-пользователю. "
                    f"Запрошено: {', '.join(sorted(selected))}; "
                    f"доступно в AlphaCRM: {', '.join(available_ids) or 'нет'}. "
                    "Очистите поле ID филиалов для импорта всех доступных филиалов "
                    "или проверьте права пользователя в АльфаCRM.",
                )
        # Every item below is committed independently, so this is an honest
        # progress denominator even if a source endpoint later returns an error.
        total = len(branches) * (len(_COLLECTION_ENDPOINTS) + 7)
        await report("Готовим импорт")
        organization = await session.get(Organization, actor.organization_id)
        alfa_only = bool(
            organization and read_workspace_profile(organization.settings) == "ALFA"
        )
        # Native Contact/Lead are the IFlow domain.  Alfa-only organizations
        # read their own typed customer/index projections below, while HYBRID
        # deliberately keeps the established linking behaviour unchanged.
        pipeline_pair = (
            None if alfa_only else await _first_pipeline(session, actor.organization_id)
        )
        counts["branch"] = len(branches)
        for branch_item in branches:
            branch = _id(branch_item.get("id"))
            await _record(session, actor.organization_id, "branch", branch, branch_item)
            # A branch marker is useful even when a later AlphaCRM endpoint is
            # unavailable. Persist it before starting the heavier sections.
            await checkpoint(f"Филиал {branch}: данные филиала")
            collected: dict[str, list[dict[str, Any]]] = {}

            # A single request with these filters includes students, leads and
            # archived cards. Without them AlfaCRM returns only a subset.
            customers = await _collect(
                client,
                branch,
                "customer",
                "customer/index",
                errors,
                {"is_study": 2, "removed": 1, "withGroups": True},
            )
            collected["customer"] = customers
            counts["customer"] = counts.get("customer", 0) + len(customers)
            for item in customers:
                record = await _record(session, actor.organization_id, "customer", branch, item)
                if not alfa_only:
                    await _project_customer(session, actor, branch, item, record, pipeline_pair)
            await checkpoint(f"Филиал {branch}: клиенты")

            for entity, path in _COLLECTION_ENDPOINTS:
                if entity == "communication":
                    items = await _collect_customer_communications(
                        client, branch, customers, errors
                    )
                else:
                    # AlfaCRM returns active groups by default. A school can have
                    # all of its historical groups archived, which otherwise makes
                    # a successful import look like it found no groups at all.
                    # `removed: 1` is AlfaCRM's documented "all groups" mode.
                    filters = {"removed": 1} if entity in {"teacher", "group"} else None
                    items = await _collect(client, branch, entity, path, errors, filters)
                collected[entity] = items
                counts[entity] = counts.get(entity, 0) + len(items)
                for item in items:
                    await _record(session, actor.organization_id, entity, branch, item)
                    await project_alfacrm_record(
                        session,
                        actor.organization_id,
                        entity,
                        branch,
                        _id(item.get("id")),
                        item,
                    )
                    await project_alfacrm_pass_record(
                        session,
                        actor.organization_id,
                        entity,
                        branch,
                        _id(item.get("id")),
                        item,
                    )
                    if entity == "teacher":
                        await _project_teacher(session, actor.organization_id, branch, item)
                # Each API collection is an independent checkpoint. A timeout
                # in a large history collection must not roll back customers,
                # payments, lessons or the preceding dictionaries.
                await checkpoint(f"Филиал {branch}: {entity}")

            # AlfaCRM defaults lesson/index to one status. Read every status
            # explicitly across the complete supported date range.
            lessons: list[dict[str, Any]] = []
            for lesson_status in (1, 2, 3):
                _merge_items(
                    lessons,
                    await _collect(
                        client,
                        branch,
                        f"lesson status={lesson_status}",
                        "lesson/index",
                        errors,
                        {
                            "date_from": "2000-01-01",
                            "date_to": "2100-12-31",
                            "status": lesson_status,
                        },
                    ),
                )
            collected["lesson"] = lessons
            counts["lesson"] = counts.get("lesson", 0) + len(lessons)
            for item in lessons:
                await _record(session, actor.organization_id, "lesson", branch, item)
            await checkpoint(f"Филиал {branch}: уроки")

            # Group membership has a mandatory group id.
            memberships: list[dict[str, Any]] = []
            for group in collected.get("group", []):
                group_id = _id(group.get("id"))
                if not group_id:
                    continue
                error_count = len(errors)
                _merge_items(
                    memberships,
                    await _collect(
                        client,
                        branch,
                        f"cgi group={group_id}",
                        f"cgi/index?group_id={group_id}",
                        errors,
                        {"group_id": group_id},
                    ),
                )
                # A missing permission/controller affects every group, so one
                # explicit warning is more useful than hundreds of duplicates.
                if len(errors) != error_count:
                    break
            collected["cgi"] = memberships
            counts["cgi"] = counts.get("cgi", 0) + len(memberships)
            for item in memberships:
                await _record(session, actor.organization_id, "cgi", branch, item)
            await checkpoint(f"Филиал {branch}: состав групп")

            # Customer tariffs and bonus balances are card-scoped endpoints.
            tariffs: list[dict[str, Any]] = []
            tariffs_available = True
            bonuses_available = True
            for customer in customers:
                customer_id = _id(customer.get("id"))
                if not customer_id:
                    continue
                if tariffs_available:
                    error_count = len(errors)
                    customer_tariffs = await _collect(
                        client,
                        branch,
                        f"customer-tariff customer={customer_id}",
                        f"customer-tariff/index?customer_id={customer_id}",
                        errors,
                        {"customer_id": customer_id, "dead": False},
                    )
                    tariffs_available = len(errors) == error_count
                    _merge_items(tariffs, customer_tariffs)
                    for item in customer_tariffs:
                        await _record(
                            session, actor.organization_id, "customer-tariff", branch, item
                        )
                if bonuses_available:
                    try:
                        bonus = await client._post(
                            f"{branch}/bonus/balance-bonus?customer_id={customer_id}", {}
                        )
                    except (RuntimeError, HTTPException) as exc:
                        message = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
                        errors.append(f"Филиал {branch}, bonus: {message}")
                        bonuses_available = False
                    else:
                        await _record(
                            session,
                            actor.organization_id,
                            "bonus",
                            branch,
                            bonus,
                            external_id=customer_id,
                        )
                        counts["bonus"] = counts.get("bonus", 0) + 1
            collected["customer-tariff"] = tariffs
            counts["customer-tariff"] = counts.get("customer-tariff", 0) + len(tariffs)
            await checkpoint(f"Филиал {branch}: тарифы и бонусы")

            test_results = await _collect(
                client,
                branch,
                "test-result",
                "test-result/index",
                errors,
                {
                    "id": None,
                    "customer_id": None,
                    "subject_id": None,
                    "date": None,
                    "grade": None,
                    "comment": None,
                },
            )
            collected["test-result"] = test_results
            counts["test-result"] = counts.get("test-result", 0) + len(test_results)
            for item in test_results:
                await _record(session, actor.organization_id, "test-result", branch, item)
            await checkpoint(f"Филиал {branch}: результаты тестов")

            dictionaries = {
                entity: {
                    _id(item.get("id")): str(
                        item.get("name") or item.get("topic") or f"#{item.get('id')}"
                    )
                    for item in collected.get(entity, [])
                }
                for entity in ("customer", "teacher", "group", "subject", "room", "lesson-status")
            }
            for item in collected.get("lesson", []):
                await _project_lesson(session, actor, branch, item, dictionaries)
            await checkpoint(f"Филиал {branch}: календарь уроков")
    finally:
        await client.close()

    integration = await session.scalar(
        select(Integration)
        .where(
            Integration.organization_id == actor.organization_id, Integration.provider == PROVIDER
        )
        .order_by(Integration.created_at.desc())
    )
    if integration is None:
        integration = Integration(organization_id=actor.organization_id, provider=PROVIDER)
        session.add(integration)
        await session.flush()
    imported_at = datetime.now(UTC).isoformat()
    integration.status = "CONNECTED" if not errors else "ERROR"
    integration.credential_ref = None
    integration.config = {
        "hostname": hostname,
        "email": data.email,
        "last_import_at": imported_at,
        "counts": counts,
    }
    integration.last_error = "; ".join(errors[:3]) if errors else None
    add_audit(
        session,
        actor,
        action="integration.alfacrm_import",
        entity_type="integration",
        entity_id=integration.id,
        old_values=None,
        new_values={
            "hostname": hostname,
            "branches": [_id(item.get("id")) for item in branches],
            "counts": counts,
            "errors": len(errors),
        },
        reason="Imported AlfaCRM data",
    )
    await session.commit()
    return {
        "branches": [{"id": item.get("id"), "name": item.get("name")} for item in branches],
        "counts": counts,
        "errors": errors,
        "imported_at": imported_at,
    }


def _job_out(job: AlfaCRMImportJob) -> AlfaCRMImportJobOut:
    total = max(job.progress_total, 0)
    percent = min(100, int((job.progress_current / total) * 100)) if total else 0
    if job.status in {"COMPLETED", "COMPLETED_WITH_WARNINGS"}:
        percent = 100
    return AlfaCRMImportJobOut(
        id=str(job.id),
        status=job.status,
        progress_current=job.progress_current,
        progress_total=total,
        progress_percent=percent,
        current_section=job.current_section,
        branches=list(job.branches or []),
        counts=dict(job.counts or {}),
        errors=list(job.errors or []),
        started_at=job.started_at.isoformat() if job.started_at else None,
        finished_at=job.finished_at.isoformat() if job.finished_at else None,
    )


async def latest_alfacrm_import(
    session: AsyncSession, actor: ActorContext
) -> AlfaCRMImportJobOut | None:
    actor.require("integrations.read")
    job = await session.scalar(
        select(AlfaCRMImportJob)
        .where(AlfaCRMImportJob.organization_id == actor.organization_id)
        .order_by(AlfaCRMImportJob.created_at.desc())
    )
    return _job_out(job) if job else None


async def list_alfacrm_branches(
    session: AsyncSession, actor: ActorContext
) -> list[dict[str, str]]:
    """Return the tenant's imported AlfaCRM branches for the global selector."""

    actor.require("integrations.read")
    rows = (
        await session.execute(
            select(ExternalImportRecord)
            .where(
                ExternalImportRecord.organization_id == actor.organization_id,
                ExternalImportRecord.provider == PROVIDER,
                ExternalImportRecord.entity_type == "branch",
            )
            .order_by(ExternalImportRecord.created_at)
        )
    ).scalars()
    branches: dict[str, str] = {}
    for row in rows:
        source = row.data.get("source", {}) if isinstance(row.data, dict) else {}
        name = source.get("name") if isinstance(source, dict) else None
        branches[row.external_id] = str(name or f"Филиал {row.external_id}")
    return [{"id": branch_id, "name": name} for branch_id, name in branches.items()]


async def start_alfacrm_import(
    session: AsyncSession, actor: ActorContext, data: AlfaCRMImportRequest
) -> AlfaCRMImportJobOut:
    """Queue a tenant import and immediately return durable progress state.

    The API key deliberately never reaches the job row. It is held only in the
    Celery broker message until the worker consumes it, allowing the browser to
    navigate away (or sign out) without aborting the transfer.
    """

    actor.require("integrations.create")
    active = await session.scalar(
        select(AlfaCRMImportJob)
        .where(
            AlfaCRMImportJob.organization_id == actor.organization_id,
            AlfaCRMImportJob.status.in_(RUNNING_STATUSES),
        )
        .order_by(AlfaCRMImportJob.created_at.desc())
    )
    if active is not None:
        return _job_out(active)

    job = AlfaCRMImportJob(
        organization_id=actor.organization_id,
        requested_by_membership_id=actor.membership_id,
        hostname=data.hostname,
        email=data.email,
        branch_ids=[branch_id for branch_id in data.branch_ids if branch_id > 0],
        status="QUEUED",
        current_section="Ожидает свободного воркера",
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)

    try:
        # Imported lazily to keep the HTTP application and Celery bootstrap free
        # of an import cycle.
        from app.worker import celery_app

        task = celery_app.send_task(
            "integrations.alfacrm_import",
            args=[str(job.id), data.api_key.get_secret_value()],
        )
    except Exception as exc:
        job.status = "FAILED"
        job.current_section = "Не удалось поставить импорт в очередь"
        job.errors = [f"Очередь импорта недоступна: {type(exc).__name__}"]
        job.finished_at = datetime.now(UTC)
        await session.commit()
        return _job_out(job)

    job.celery_task_id = task.id
    await session.commit()
    return _job_out(job)


async def run_alfacrm_import_job(
    session: AsyncSession, job_id: UUID, api_key: str
) -> dict[str, Any]:
    """Execute one queued job in a worker-owned database session."""

    job = await session.get(AlfaCRMImportJob, job_id)
    if job is None:
        return {"status": "MISSING"}
    if job.status not in RUNNING_STATUSES:
        return {"status": job.status}

    job.status = "RUNNING"
    job.started_at = job.started_at or datetime.now(UTC)
    job.current_section = "Подключаемся к АльфаCRM"
    await session.commit()

    async def update_progress(
        current: int,
        total: int,
        section: str,
        counts: dict[str, int],
        errors: list[str],
    ) -> None:
        job.progress_current = current
        job.progress_total = total
        job.current_section = section
        job.counts = dict(counts)
        job.errors = list(errors)
        await session.commit()

    try:
        actor = await resolve_principal(
            session, job.organization_id, job.requested_by_membership_id
        )
        result = await import_alfacrm(
            session,
            actor,
            AlfaCRMImportRequest(
                hostname=job.hostname,
                email=job.email,
                api_key=api_key,
                branch_ids=list(job.branch_ids or []),
            ),
            on_progress=update_progress,
        )
    except (HTTPException, PrincipalUnavailable) as exc:
        message = exc.detail if isinstance(exc, HTTPException) else str(exc)
        job.status = "FAILED"
        job.current_section = "Импорт остановлен"
        job.errors = [*list(job.errors or []), str(message)]
        job.finished_at = datetime.now(UTC)
        await session.commit()
        return {"status": job.status, "error": str(message)}
    except Exception as exc:
        job.status = "FAILED"
        job.current_section = "Импорт остановлен из-за внутренней ошибки"
        job.errors = [*list(job.errors or []), f"Внутренняя ошибка: {type(exc).__name__}"]
        job.finished_at = datetime.now(UTC)
        await session.commit()
        raise

    job.branches = list(result["branches"])
    job.counts = dict(result["counts"])
    job.errors = list(result["errors"])
    job.progress_current = max(job.progress_current, job.progress_total)
    job.status = "COMPLETED_WITH_WARNINGS" if job.errors else "COMPLETED"
    job.current_section = "Импорт завершён"
    job.finished_at = datetime.now(UTC)
    await session.commit()
    return {"status": job.status, "counts": job.counts, "errors": len(job.errors)}
