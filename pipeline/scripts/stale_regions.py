"""TARGET_REGIONS(권역) 지역 파일 중 오늘(KST) 갱신되지 않은 것을 센다.

  TARGET_REGIONS=26,31,48 python3 -m pipeline.scripts.stale_regions

stdout 에 개수만, stderr 에 목록(최대 10건)을 낸다. daily-data 의 보충 모드에서
수집 잡이 자기 권역을 다시 받을지 정하는 데 쓴다. 표준 라이브러리만 쓴다
(setup-python·pip 전에 러너의 python3 로 돈다).

판정 기준은 build.rebuild_outputs 의 staleCount 와 같다: 파일 없음 / 손상 / generatedAt 날짜가 오늘 아님.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone

from .. import config

KST = timezone(timedelta(hours=9))
TRADE_DIRS = ("apt", "commercial", "land")


def stale_files(today_iso: str) -> list[str]:
    out: list[str] = []
    for region in config.load_regions():
        for kind in TRADE_DIRS:
            path = config.OUT_DIR / kind / f"{region.code}.json"
            label = f"{kind}/{region.code} {region.name}"
            if not path.exists():
                out.append(f"{label}: 미수집")
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                out.append(f"{label}: 파일 손상")
                continue
            if data.get("generatedAt", "")[:10] != today_iso:
                out.append(f"{label}: {data.get('generatedAt', '?')[:10]} 자료")
    return out


def main() -> int:
    today = datetime.now(KST).date().isoformat()
    stale = stale_files(today)
    for line in stale[:10]:
        print(f"  {line}", file=sys.stderr)
    if len(stale) > 10:
        print(f"  … 외 {len(stale) - 10}건", file=sys.stderr)
    print(len(stale))
    return 0


if __name__ == "__main__":
    sys.exit(main())
