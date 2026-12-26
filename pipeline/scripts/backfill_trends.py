"""동향 분석 백필 — git 히스토리의 월말 스냅숏을 재생해 trend_history.json 을 만든다.

    python3 -m pipeline.scripts.backfill_trends            # 히스토리·trend.json 생성
    python3 -m pipeline.scripts.backfill_trends --dry-run  # 요약만 출력

· 매일 빌드는 창 안의 달을 최신 값으로 덮어쓰므로, 달마다 마지막 스냅숏 하나만 재생해도
  매일 재생한 것과 같은 히스토리가 된다. 예측 기록도 '그 달 마지막 날의 점수'로 고정된다.
· 이미 있는 trend_history.json 은 덮어쓴다 — 히스토리가 원본이라 언제든 다시 만들 수 있다.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import date

from .. import config, trends
from .backfill_tracker import DATA, Git, day_commits


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    started = time.time()

    g = Git()
    days = day_commits()
    by_month: dict[str, tuple[str, str]] = {}
    for d, c in days:
        by_month[d[:7]] = (d, c)  # 달마다 마지막 스냅숏
    snaps = [by_month[k] for k in sorted(by_month)]

    h = {"version": 1, "regions": {}, "predictions": {}}
    payload = None
    for d, c in snaps:
        meta = g.json(c, f"{DATA}/meta.json") or {}
        months = meta.get("months") or []
        summ = g.json(c, f"{DATA}/summary/apt.json") or {}
        regions = summ.get("regions") or []
        for r in regions:
            docs = {k: g.json(c, f"{DATA}/{k}/{r['code']}.json") for k in trends.KINDS}
            trends.merge_window(h, r["code"], trends.region_window(docs, months))
        payload = trends.build_payload(h, date.fromisoformat(d), regions)
        bt = payload["backtest"]
        print(f"  {d} {c[:9]} 창 {','.join(months)} · 신호 {payload['signalMonth']} · 검증 {bt['tests']}회")

    if payload is None:
        print("스냅숏 없음")
        return 1
    for n in payload["nation"]:
        print(f"  {n['ym']} 전국 {n.get('chg')}% 상승지역 {n.get('upShare')}% 아파트 {n['apt']['count']}건{' (잠정)' if n['provisional'] else ''}")
    for t in payload["track"]:
        print(f"  예측 {t['signalYm']}→{t['targetYm']}: " + (
            "결과 대기" if t["pending"] else
            f"상위20% 상승 {t['topUp']}% · 하위20% {t['botUp']}% · 전체 {t['allUp']}% · IC {t['ic']}{' (잠정)' if t['provisional'] else ''}"))
    top = sorted([r for r in payload["regions"] if r["score"] is not None], key=lambda r: -r["score"])[:10]
    print("  상승 신호 상위:", ", ".join(f"{r['sido'][:2]} {r['name']}({r['score']})" for r in top))
    if not args.dry_run:
        trends.save_history(h)
        out = config.OUT_DIR / "trend.json"
        out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"저장: {trends.HISTORY_PATH} · {out} ({out.stat().st_size/1024:.1f} KB)")
    print(f"{time.time()-started:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
