from __future__ import annotations

import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Madrid")
now = datetime.now(TZ)

if len(sys.argv) > 1 and sys.argv[1] == "--check-dst":
    sched = sys.argv[2] if len(sys.argv) > 2 else ""
    expected = "45 5 * * *" if bool(now.dst()) else "45 6 * * *"
    print("true" if sched == expected else "false")
    raise SystemExit(0)

# A las 07:45 CET/CEST en España, la jornada NBA cerrada es la del día anterior
print((now.date() - timedelta(days=1)).isoformat())
