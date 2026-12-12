import os
import sys
import tempfile
from pathlib import Path

# окрема тимчасова БД для тестів (має бути задана до імпорту app.config)
os.environ.setdefault("LOGSENSE_DB", os.path.join(tempfile.mkdtemp(), "test.db"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
