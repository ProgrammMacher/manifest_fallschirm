import os
import sys

from app import create_app

os.environ["MANIFEST_AUTO_DB_UPGRADE"] = "1"
try:
    create_app()
except Exception as exc:
    print(f"MIGRATION_ERROR: {exc}", file=sys.stderr)
    raise SystemExit(1) from exc
print("MIGRATION_OK")
