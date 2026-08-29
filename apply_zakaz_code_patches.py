"""
Code patches needed to run this CRM under the /zakaz path prefix (as
opposed to being the only thing served at a domain's root, which is what
the project assumes by default).

1. backend/app/core/config.py — adds api_root_path setting (env: API_ROOT_PATH)
2. backend/app/main.py — passes it to FastAPI(root_path=...), so the
   OpenAPI schema, redirect URLs and Swagger UI work correctly when nginx
   strips /zakaz/api before proxying to the backend.
3. frontend/next.config.ts — sets basePath: "/zakaz" (hardcoded — this
   build is dedicated to this one deployment path; Next.js requires
   basePath to be known at build time, it cannot be an env var read at
   runtime).

Run this from the crm-ai-main project root (where backend/ and frontend/
live), BEFORE building the Docker images.

    python3 apply_zakaz_code_patches.py

Creates .bak_zakaz backups next to each file. Safe to re-run.
"""
import shutil
import sys
from pathlib import Path

CONFIG_PY = Path("backend/app/core/config.py")
MAIN_PY = Path("backend/app/main.py")
NEXT_CONFIG = Path("frontend/next.config.ts")

for required in (CONFIG_PY, MAIN_PY, NEXT_CONFIG):
    if not required.exists():
        print(f"ERROR: {required} not found. Run this from the crm-ai-main project root.")
        sys.exit(1)

config_src = CONFIG_PY.read_text(encoding="utf-8")
main_src = MAIN_PY.read_text(encoding="utf-8")
next_src = NEXT_CONFIG.read_text(encoding="utf-8")

MARKER = "# ZAKAZ_SUBPATH_DEPLOYMENT_V1"

if MARKER in config_src:
    print("Already patched (marker found). Nothing to do.")
    sys.exit(0)

# ---------------------------------------------------------------------------
# 1. config.py: add api_root_path
# ---------------------------------------------------------------------------
OLD_FIELD = '    log_level: str = "INFO"\n'
if config_src.count(OLD_FIELD) != 1:
    print(f"ERROR: expected 1 occurrence of log_level field in config.py, found {config_src.count(OLD_FIELD)}.")
    sys.exit(1)
NEW_FIELD = (
    OLD_FIELD
    + "    " + MARKER + "\n"
    '    api_root_path: str = ""  # e.g. "/zakaz/api" when served behind a path-prefixed reverse proxy\n'
)
config_src = config_src.replace(OLD_FIELD, NEW_FIELD, 1)
shutil.copy(CONFIG_PY, CONFIG_PY.with_suffix(".py.bak_zakaz"))
CONFIG_PY.write_text(config_src, encoding="utf-8")
print(f"Patched {CONFIG_PY}")

# ---------------------------------------------------------------------------
# 2. main.py: use it
# ---------------------------------------------------------------------------
OLD_APP = 'app = FastAPI(title=settings.app_name, version="0.1.0")\n'
if main_src.count(OLD_APP) != 1:
    print(f"ERROR: expected 1 occurrence of FastAPI(...) in main.py, found {main_src.count(OLD_APP)}.")
    sys.exit(1)
NEW_APP = (
    "# " + MARKER + "\n"
    'app = FastAPI(title=settings.app_name, version="0.1.0", root_path=settings.api_root_path)\n'
)
main_src = main_src.replace(OLD_APP, NEW_APP, 1)
shutil.copy(MAIN_PY, MAIN_PY.with_suffix(".py.bak_zakaz"))
MAIN_PY.write_text(main_src, encoding="utf-8")
print(f"Patched {MAIN_PY}")

# ---------------------------------------------------------------------------
# 3. next.config.ts: basePath
# ---------------------------------------------------------------------------
OLD_NEXT = (
    "const nextConfig: NextConfig = {\n"
    '  output: "standalone",\n'
    "  reactStrictMode: true,\n"
    "};\n"
)
if next_src.count(OLD_NEXT) != 1:
    print(f"ERROR: expected 1 occurrence of nextConfig block in next.config.ts, found {next_src.count(OLD_NEXT)}.")
    sys.exit(1)
NEW_NEXT = (
    "/* " + MARKER + " */\n"
    "const nextConfig: NextConfig = {\n"
    '  output: "standalone",\n'
    "  reactStrictMode: true,\n"
    '  basePath: "/zakaz",\n'
    "};\n"
)
next_src = next_src.replace(OLD_NEXT, NEW_NEXT, 1)
shutil.copy(NEXT_CONFIG, NEXT_CONFIG.with_suffix(".ts.bak_zakaz"))
NEXT_CONFIG.write_text(next_src, encoding="utf-8")
print(f"Patched {NEXT_CONFIG}")

print("\nDone. Verify with:")
print("  python3 -c \"import ast; ast.parse(open('backend/app/core/config.py').read())\"")
print("  python3 -c \"import ast; ast.parse(open('backend/app/main.py').read())\"")
