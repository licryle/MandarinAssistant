"""Make site/scripts/ importable from the test suite."""
import sys
from pathlib import Path

SITE_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
if str(SITE_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SITE_SCRIPTS))
