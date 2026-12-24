"""추천 실적 백필 — git 히스토리의 매일 데이터 커밋을 처음부터 다시 재생해 pick_tracker.json 을 만든다.

    python3 -m pipeline.scripts.backfill_tracker            # 상태·performance.json 생성
    python3 -m pipeline.scripts.backfill_tracker --dry-run  # 요약만 출력

· 날짜마다 마지막 데이터 커밋 1개를 그날 스냅숏으로 쓴다.
· 그날 screener.json 의 dailyPicks 를 등록하고, 공매는 매일·급매는 7일마다(마지막 날 포함) 관찰한다.
  급매 후속 거래는 누적되므로 7일 간격이어도 빠지는 거래가 없다(수집 창이 3개월).
· 이미 있는 pick_tracker.json 은 덮어쓴다 — 히스토리가 원본이라 언제든 다시 만들 수 있다.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import date

from .. import config, tracker

DATA = "web/public/data"
URGENT_EVERY = 7


class Git:
    """git cat-file --batch 로 커밋별 파일을 빠르게 읽는다."""

    def __init__(self) -> None:
        self.p = subprocess.Popen(
            ["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )

    def read(self, commit: str, path: str) -> bytes | None:
        assert self.p.stdin and self.p.stdout
        self.p.stdin.write(f"{commit}:{path}\n".encode())
        self.p.stdin.flush()
        header = self.p.stdout.readline().split()
        if len(header) < 3 or header[1] != b"blob":
            return None
        size = int(header[2])
        body = self.p.stdout.read(size)
        self.p.stdout.read(1)
        return body

    def json(self, commit: str, path: str):
        b = self.read(commit, path)
        return json.loads(b) if b else None


def day_commits() -> list[tuple[str, str]]:
    """(KST 날짜, 그날 마지막 데이터 커밋) — meta.json 의 generatedAt 날짜 기준."""
    out = subprocess.run(
        ["git", "log", "--reverse", "--format=%H", "--", f"{DATA}/meta.json"],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    g = Git()
    by_day: dict[str, str] = {}
    for c in out:
        meta = g.json(c, f"{DATA}/meta.json")
        if not meta or meta.get("mock"):
            continue
        d = (meta.get("generatedAt") or "")[:10]
        if d:
            by_day[d] = c  # 뒤 커밋이 덮어써 그날 마지막 것이 남는다
    return sorted(by_day.items())


def auction_items(g: Git, commit: str) -> list[dict]:
    names = subprocess.run(
        ["git", "ls-tree", "--name-only", commit, f"{DATA}/auction/"],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    items: list[dict] = []
    for n in names:
        if n.endswith("index.json") or not n.endswith(".json"):
            continue
        d = g.json(commit, n)
        if d:
            items.extend(d.get("items", []))
    return items


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    started = time.time()

    days = day_commits()
    g = Git()
    regions = tracker.region_index(
        json.loads((config.OUT_DIR / "summary" / "apt.json").read_text(encoding="utf-8"))["regions"]
    )
    state = {"version": 1, "picks": {}}
    last_urgent: date | None = None
    registered_days = 0

    for i, (d, commit) in enumerate(days):
        day = date.fromisoformat(d)
        cache: dict[tuple[str, str], dict | None] = {}

        def load_trade(kind: str, code: str, _c=commit, _cache=cache):
            k = (kind, code)
            if k not in _cache:
                _cache[k] = g.json(_c, f"{DATA}/{kind}/{code}.json")
            return _cache[k]

        scr = g.json(commit, f"{DATA}/screener.json") or {}
        picks = scr.get("dailyPicks") or []
        by_no = tracker.auction_index(auction_items(g, commit)) if (picks or state["picks"]) else {}
        if picks:
            pick_day = date.fromisoformat(scr.get("generatedAt", d)[:10])
            n = tracker.register(
                state, picks, (scr.get("coach") or {}).get("pickKind"),
                pick_day, regions, load_trade, by_no,
            )
            registered_days += 1 if n else 0
        if not state["picks"]:
            continue
        if by_no:
            tracker.observe_auction(state, by_no, day)
        last = i == len(days) - 1
        if last or last_urgent is None or (day - last_urgent).days >= URGENT_EVERY:
            tracker.observe_urgent(state, load_trade, day)
            last_urgent = day
        print(f"  {d} {commit[:9]} 추천 {len(picks)} · 누적 {len(state['picks'])}", file=sys.stderr)

    final_day = date.fromisoformat(days[-1][0])
    perf = tracker.build_performance(state, final_day)
    u, a = perf["urgent"], perf["auction"]
    print(f"\n데이터 {len(days)}일 · 추천 등록 {registered_days}일 · 누적 {perf['total']}건 ({perf['since']}~)")
    print(f"급매 {u['n']}건: 할인확인 {u['confirmed']} · 약한확인 {u['weak']} · 시세하락 {u['refuted']} · "
          f"해제 {u['cancelled']} · 대기 {u['pending']} → 확인률 {u['confirmRate']}% (중위 유지율 {u['medianRetention']}%)")
    for k, s in u["byKind"].items():
        print(f"  {k}: {s['n']}건 판정 {s['judged']} 확인률 {s['confirmRate']}% 유지율 {s['holdRate']}%")
    print(f"공매 {a['n']}건: 진행 {a['open']} · 낙찰추정 {a['closed']} · 취소추정 {a['withdrawn']} · "
          f"추가유찰 평균 {a['avgExtraFails']} · 종결까지 중위 {a['medianDaysToClose']}일")
    print(f"{time.time()-started:.0f}s")
    if args.dry_run:
        return 0
    tracker.save_state(state)
    (config.OUT_DIR / "performance.json").write_text(
        json.dumps(perf, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )
    print(f"저장: {tracker.TRACK_PATH} · {config.OUT_DIR / 'performance.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
