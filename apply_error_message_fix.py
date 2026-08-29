"""
Fixes errorMessage() in frontend/src/lib/api.ts: it can extract a message
from `detail` when it's a string, or an object with `.message`, but NOT
when it's an ARRAY — which is exactly the shape FastAPI/Pydantic uses for
422 validation errors:

    {"detail": [{"loc": ["body", "password"], "msg": "...", "type": "..."}]}

Without this, EVERY validation error (wrong field length, bad email, etc.)
shows the generic, unhelpful "Request failed" in the UI instead of the
real reason — confirmed live: nginx access logs show real 422 responses
with a 160-byte JSON body, but the UI never showed the actual message.

Run this from the crm-ai-main project root (where frontend/ lives):

    python3 apply_error_message_fix.py

Creates a .bak_zakaz2 backup. Safe to re-run.

IMPORTANT: rebuild + restart frontend afterward (client-side bundled code):

    docker compose -f docker/docker-compose.yml -f docker/docker-compose.prod.yml -f docker/docker-compose.zakaz.yml build frontend
    docker compose -f docker/docker-compose.yml -f docker/docker-compose.prod.yml -f docker/docker-compose.zakaz.yml up -d frontend
"""
import shutil
import sys
from pathlib import Path

TARGET = Path("frontend/src/lib/api.ts")
MARKER = "// ZAKAZ_ERROR_MESSAGE_ARRAY_FIX_V1"

if not TARGET.exists():
    print(f"ERROR: {TARGET} not found. Run this from the crm-ai-main project root.")
    sys.exit(1)

src = TARGET.read_text(encoding="utf-8")

if MARKER in src:
    print("Already patched (marker found). Nothing to do.")
    sys.exit(0)

OLD = (
    "function errorMessage(data: unknown): string {\n"
    "  if (!data || typeof data !== \"object\") return \"Request failed\";\n"
    "  const payload = data as { detail?: unknown; message?: unknown };\n"
    "  if (typeof payload.message === \"string\") return payload.message;\n"
    "  if (typeof payload.detail === \"string\") return payload.detail;\n"
    "  if (payload.detail && typeof payload.detail === \"object\") {\n"
    "    const detail = payload.detail as { message?: unknown };\n"
    "    if (typeof detail.message === \"string\") return detail.message;\n"
    "  }\n"
    "  return \"Request failed\";\n"
    "}\n"
)
if src.count(OLD) != 1:
    print(f"ERROR: expected exactly 1 occurrence of errorMessage(), found {src.count(OLD)}. Aborting.")
    sys.exit(1)

NEW = (
    MARKER + "\n"
    "function errorMessage(data: unknown): string {\n"
    "  if (!data || typeof data !== \"object\") return \"Request failed\";\n"
    "  const payload = data as { detail?: unknown; message?: unknown };\n"
    "  if (typeof payload.message === \"string\") return payload.message;\n"
    "  if (typeof payload.detail === \"string\") return payload.detail;\n"
    "  // FastAPI/Pydantic 422 validation errors: detail is an array of\n"
    "  // {loc, msg, type} objects — join their human-readable messages.\n"
    "  if (Array.isArray(payload.detail)) {\n"
    "    const messages = payload.detail\n"
    "      .map((item) => {\n"
    "        if (item && typeof item === \"object\" && \"msg\" in item) {\n"
    "          const entry = item as { loc?: unknown; msg?: unknown };\n"
    "          const field = Array.isArray(entry.loc) ? entry.loc[entry.loc.length - 1] : undefined;\n"
    "          const msg = typeof entry.msg === \"string\" ? entry.msg : \"\";\n"
    "          return field ? `${field}: ${msg}` : msg;\n"
    "        }\n"
    "        return typeof item === \"string\" ? item : \"\";\n"
    "      })\n"
    "      .filter(Boolean);\n"
    "    if (messages.length) return messages.join(\"; \");\n"
    "  }\n"
    "  if (payload.detail && typeof payload.detail === \"object\") {\n"
    "    const detail = payload.detail as { message?: unknown };\n"
    "    if (typeof detail.message === \"string\") return detail.message;\n"
    "  }\n"
    "  return \"Request failed\";\n"
    "}\n"
)
src = src.replace(OLD, NEW, 1)

backup = TARGET.with_suffix(".ts.bak_zakaz2")
shutil.copy(TARGET, backup)
TARGET.write_text(src, encoding="utf-8")

print(f"Patched {TARGET}")
print(f"Backup saved to {backup}")
print("\nNow REBUILD and restart the frontend:")
print("  docker compose -f docker/docker-compose.yml -f docker/docker-compose.prod.yml -f docker/docker-compose.zakaz.yml build frontend")
print("  docker compose -f docker/docker-compose.yml -f docker/docker-compose.prod.yml -f docker/docker-compose.zakaz.yml up -d frontend")
