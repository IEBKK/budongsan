"""공매 산출물 읽기·쓰기.

전국 단일 파일(auction/onbid.json, 7MB+)을 시도별로 나눈다.

  auction/index.json   머리 정보(summary·generatedAt 등) + 시도 파일 목록
                       shards: [{"k": 파일 키, "n": 물건 수, "b": [남, 서, 북, 동]}]
  auction/{k}.json     {"items": [...]} — 해당 시도(또는 그 일부) 물건

파일 키는 보통 시도 2자리("11")다. 한 시도가 SHARD_MAX_BYTES 를 넘으면 물건 분포의
긴 축(위도/경도)을 따라 중간값에서 반으로 나누기를 반복해 "41-1", "41-2" … 로 쓴다
(경기는 대략 북부/남부로 갈린다). 지역이 붙어 있게 나눠야 화면 영역 기준 로딩이 의미가 있다.

프런트는 index.json 을 먼저 받고, 지도 영역과 경계상자(b)가 겹치는 시도 파일만 받는다.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from . import config

# 파일당 목표 크기(build.SIZE_WARN_BYTES 1MB)보다 여유를 둔다.
SHARD_MAX_BYTES = 900_000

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


def _payload_bytes(items: list[dict]) -> int:
    # build.write_json 과 같은 직렬화
    return len(json.dumps({"items": items}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _split(items: list[dict], max_bytes: int) -> list[list[dict]]:
    """max_bytes 이하가 될 때까지 긴 축의 중간값에서 반으로 나눈다."""
    if len(items) < 2 or _payload_bytes(items) <= max_bytes:
        return [items]
    s, w, n, e = _bbox(items)
    # 경도 1도는 한반도 위도에서 위도 1도의 약 0.8배 길이
    axis = "lat" if (n - s) >= (e - w) * 0.8 else "lng"
    ordered = sorted(items, key=lambda i: (i[axis], i["id"]))
    mid = len(ordered) // 2
    return _split(ordered[:mid], max_bytes) + _split(ordered[mid:], max_bytes)


def write(
    header: dict, items: list[dict], write_json: Writer, max_bytes: int = SHARD_MAX_BYTES
) -> int:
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
        parts = _split(by_sido[sido], max_bytes)
        for idx, group in enumerate(parts, 1):
            key = sido if len(parts) == 1 else f"{sido}-{idx}"
            total += write_json(out_dir / f"{key}.json", {"items": group})
            shards.append({"k": key, "n": len(group), "b": _bbox(group)})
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
