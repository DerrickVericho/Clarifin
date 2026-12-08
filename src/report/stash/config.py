"""Where the report's mapping and framework files live."""

from pathlib import Path

REPORT_DIR = Path(__file__).resolve().parent
MAPPINGS_DIR = REPORT_DIR / "mappings"
FRAMEWORKS_DIR = REPORT_DIR / "frameworks"

COMMON = "common"
