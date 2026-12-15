"""공매 산출물 읽기·쓰기.

전국 단일 파일(auction/onbid.json, 7MB+)을 시도별로 나눈다.

  auction/index.json   머리 정보(summary·generatedAt 등) + 시도 파일 목록
                       shards: [{"k": 시도2자리, "n": 물건 수, "b": [남, 서, 북, 동]}]
  auction/{k}.json     {"items": [...]} — 해당 시도 물건

프런트는 index.json 을 먼저 받고, 지도 영역과 경계상자(b)가 겹치는 시도 파일만 받는다.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from . import config

# write_json(path, payload) -> 쓴 바이트 수 (build.write_json, 순환 import 를 피하려고 주입받는다)
Writer = Callable[[Path, dict], int]


def auction_dir() -> Path:
    return config.OUT_DIR / "auction"


def index_path() -> Path:
    return auction_dir() / "index.json"


def legacy_path() -> Path:
    """분할 전 단일 파일"""
    return auction_dir() / "onbid.json"


def exists() -> bool:
    return index_path().exists()


def _bbox(items: list[dict]) -> list[float]:
    lats = [i["lat"] for i in items]
    lngs = [i["lng"] for i in items]
    return [
        round(min(lats), 4),
        round(min(lngs), 4),
        round(max(lats), 4),
        round(max(lngs), 4),
    ]


def write(header: dict, items: list[dict], write_json: Writer) -> int:
    """header(summary 등) + items 를 시도별 파일로 쓴다. 쓴 바이트 수 합계를 돌려준다.

    시도 개편으로 사라진 파일이 남지 않게 디렉터리의 JSON 을 비우고 다시 쓴다.
    """
    out_dir = auction_dir()
    if out_dir.exists():
        for old in out_dir.glob("*.json"):
            old.unlink()

    by_sido: dict[str, list[dict]] = {}
    for it in items:
        by_sido.setdefault(it["regionCode"][:2], []).append(it)

    total = 0
    shards = []
    for sido in sorted(by_sido):
        group = by_sido[sido]
        total += write_json(out_dir / f"{sido}.json", {"items": group})
        shards.append({"k": sido, "n": len(group), "b": _bbox(group)})
    total += write_json(
        index_path(),
        {**header, "count": len(items), "shards": shards},
    )
    return total


def read_items() -> list[dict] | None:
    """디스크의 공매 물건 전체. 산출물이 없으면 None."""
    if not exists():
        return None
    index = json.loads(index_path().read_text(encoding="utf-8"))
    items: list[dict] = []
    for s in index["shards"]:
        shard = json.loads((auction_dir() / f"{s['k']}.json").read_text(encoding="utf-8"))
        items.extend(shard["items"])
    return items


def migrate_legacy(write_json: Writer) -> bool:
    """분할 전 onbid.json 만 있으면 시도별 파일로 옮긴다.

    공매 수집이 실패한 날(--tolerate-failures)에도 직전 자료가 새 형식으로 남게 하려는 것.
    옮겼으면 True.
    """
    legacy = legacy_path()
    if exists() or not legacy.exists():
        return False
    data = json.loads(legacy.read_text(encoding="utf-8"))
    items = data.pop("items")
    write(data, items, write_json)  # write 가 onbid.json 도 지운다
    print(f"  공매 단일 파일을 시도별 파일로 옮김 ({len(items)}건)")
    return True
