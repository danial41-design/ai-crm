from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.context import ActorContext, RecordScope


def actor(*permissions: str) -> ActorContext:
    return ActorContext(
        uuid4(),
        uuid4(),
        uuid4(),
        frozenset(permissions),
        frozenset({"EMPLOYEE"}),
        RecordScope.ASSIGNED,
    )


def test_permission_denied_fails_closed() -> None:
    with pytest.raises(HTTPException) as error:
        actor("contacts.read").require("contacts.delete")
    assert error.value.status_code == 403


def test_wildcard_owner_permission() -> None:
    actor("*").require("pipelines.delete")
