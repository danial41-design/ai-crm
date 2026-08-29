"""The 0014 migration's matcher: which automations count as the superseded action."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

_PATH = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "0014_pause_ai_reply_whatsapp.py"
)


def _load() -> ModuleType:
    # Loaded by file path, not dotted import: the installed `alembic` package on
    # site-packages shadows this project's own top-level `alembic/` directory, so
    # `import alembic.versions...` would resolve to the wrong package entirely.
    spec = importlib.util.spec_from_file_location("legacy_ai_reply_migration", _PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_matches_an_automation_using_the_legacy_action() -> None:
    migration = _load()
    actions = [{"type": "ai_reply_whatsapp", "prompt": "Ответь клиенту."}]
    assert migration._uses_legacy_ai_reply(actions) is True


def test_matches_when_the_legacy_action_is_one_of_several() -> None:
    migration = _load()
    actions = [{"type": "create_task", "title": "x"}, {"type": "ai_reply_whatsapp"}]
    assert migration._uses_legacy_ai_reply(actions) is True


def test_does_not_match_other_actions() -> None:
    migration = _load()
    assert migration._uses_legacy_ai_reply([{"type": "send_whatsapp", "body": "x"}]) is False
    assert migration._uses_legacy_ai_reply([]) is False
    assert migration._uses_legacy_ai_reply(None) is False
    assert migration._uses_legacy_ai_reply("not-a-list") is False
