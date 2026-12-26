"""M1/M3 파이프라인 진입점.

  python3 -m pipeline.build                      # 실 API 수집 (키 필요)
  python3 -m pipeline.build --mock               # 합성 데이터로 산출물 생성 (키 불필요)
  python3 -m pipeline.build --types apt,auction  # 일부 유형만
  python3 -m pipeline.build --regions 11680,11650

산출물은 OUT_DIR(기본 web/public/data) 아래에 쓰이고, 그대로 정적 배포된다.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone

from . import auction_store, config, mock, transform
from .geocode import Geocoder
from .sources import molit_apt, molit_commercial, molit_land, onbid
from .sources.common import EMPTY_DIAG, redact_keys

KST = timezone(timedelta(hours=9))
SIZE_WARN_BYTES = 1_000_000  # 3.4 파일당 목표 크기
AUCTION_SEEN_PATH = config.CACHE_DIR / "auction_seen.json"

# 시군구 단위로 수집되는 실거래가 3종. (출력 디렉터리, 실 수집 함수, 모의 생성 함수)
TRADE_TYPES = {
    "apt": ("apt", molit_apt.fetch_month, mock.generate_apt),
    "commercial": ("commercial", molit_commercial.fetch_month, mock.generate_commercial),
    "land": ("land", molit_land.fetch_month, mock.generate_land),
}
ALL_TYPES = [*TRADE_TYPES, "auction"]


def _read_json(path):
    """없거나 깨진 파일은 None."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def write_json(path, payload) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")
    size = len(text.encode("utf-8"))
    if size > SIZE_WARN_BYTES:
        print(f"  [warn] {path.name} {size/1e6:.2f} MB — 분할 기준 재검토 필요")
    return size


def write_search_index(groups: list[dict]) -> int:
    """검색 인덱스를 시도(코드 앞 2자리)별 파일로 나눠 쓴다.

    search/index.json 이 파일 목록이고, 프런트는 첫 입력 때 전부 병렬로 받는다.
    시도 개편으로 사라진 파일이 남지 않게 디렉터리를 비우고 다시 쓴다.
    """
    out_dir = config.OUT_DIR / "search"
    if out_dir.exists():
        for old in out_dir.glob("*.json"):
            old.unlink()
    legacy = config.OUT_DIR / "search-index.json"  # 분할 전 단일 파일
    if legacy.exists():
        legacy.unlink()

    by_sido: dict[str, list[dict]] = {}
    for g in groups:
        by_sido.setdefault(g["c"][:2], []).append(g)

    total = 0
    shards = []
    for sido in sorted(by_sido):
        regions = by_sido[sido]
        total += write_json(out_dir / f"{sido}.json", {"regions": regions})
        shards.append({"k": sido, "n": sum(len(g["items"]) for g in regions)})
    total += write_json(
        out_dir / "index.json",
        {"count": sum(s["n"] for s in shards), "shards": shards},
    )
    return total


def load_seen() -> dict[str, str]:
    if AUCTION_SEEN_PATH.exists():
        try:
            return json.loads(AUCTION_SEEN_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_seen(seen: dict[str, str], keep_keys: set[str]) -> None:
    """종료된 물건 키가 무한히 쌓이지 않도록, 이번에 본 것만 남긴다."""
    AUCTION_SEEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    pruned = {k: v for k, v in seen.items() if k in keep_keys}
    AUCTION_SEEN_PATH.write_text(
        json.dumps(pruned, ensure_ascii=False, sort_keys=True, indent=0), encoding="utf-8"
    )


# 2026-11-28~29: 3종 API 가 예외 없이 전 지역 0건을 돌려줬고, 빈 파일이 그대로 커밋·배포됐다.
# 시군구 여러 곳 × 롤링 3개월이 통째로 0건인 건 사실상 불가능하므로 API 이상으로 본다.
ZERO_DEAL_MIN_REGIONS = 5
ZERO_DEAL_REASON = "정상 응답이나 전 지역 0건 — API 이상 의심, 기존 자료 유지"


def zero_deal_suspicious(regions_ok: int, deal_total: int, is_mock: bool) -> bool:
    return not is_mock and regions_ok >= ZERO_DEAL_MIN_REGIONS and deal_total == 0


def print_empty_diag(kind: str, regions_ok: int) -> None:
    diag = EMPTY_DIAG
    print(
        f"::error::[{kind}] 응답은 정상인데 {regions_ok}개 지역 전부 0건 — 파일을 쓰지 않는다 (기존 자료 유지)",
        file=sys.stderr,
    )
    print(
        f"  진단: 빈 첫 페이지 {diag['empty_pages']}회 / 파싱 탈락 item {diag['raw_items_dropped']}개 / 표본({diag['sample_kind']}):",
        file=sys.stderr,
    )
    print(f"  {redact_keys(diag['sample'])}", file=sys.stderr)


def collect_trade_type(
    kind: str, regions, months, args, session, geocoder
) -> tuple[int, int, list[str]]:
    """실거래가 1종을 전 지역 수집하고 지역별 JSON 을 쓴다.

    요약·검색 인덱스는 여기서 만들지 않는다 — 권역 분할 실행에서 이번에 안 돈
    지역이 전국 요약에서 빠지지 않도록, main() 이 디스크 파일 전체로 재구성한다.
    """
    out_dir, fetch, make_mock = TRADE_TYPES[kind]
    failed: list[str] = []
    total_deals = 0
    total_bytes = 0

    # 1단계: 전 지역을 먼저 받아 둔다. 파일은 0건 가드를 통과한 뒤에만 쓴다.
    fetched: list[tuple[int, object, list]] = []
    for idx, region in enumerate(regions, 1):
        try:
            if args.mock:
                deals = make_mock(region, months)
            else:
                deals = []
                for ym in months:
                    deals.extend(fetch(session, region.code, ym))
        except Exception as exc:  # noqa: BLE001 - 한 지역 실패가 전체를 막지 않게 한다
            # 실패 사유는 공개 로그·meta.json 으로 나가므로 인증키를 가린다.
            reason = redact_keys(str(exc))
            print(f"  [{idx}/{len(regions)}] {region.name} 실패: {reason}", file=sys.stderr)
            failed.append(f"{kind}/{region.code} {region.name}: {reason}")
            continue
        fetched.append((idx, region, deals))

    if zero_deal_suspicious(len(fetched), sum(len(d) for _, _, d in fetched), args.mock):
        print_empty_diag(kind, len(fetched))
        for _, region, _ in fetched:
            failed.append(f"{kind}/{region.code} {region.name}: {ZERO_DEAL_REASON}")
        return 0, 0, failed

    # 2단계: 지오코딩·파일 쓰기
    for idx, region, deals in fetched:
        items = transform.build_trade_items(
            deals, region, lambda d, r=region: geocoder.resolve(r, d.umd, d.jibun), kind=kind
        )
        size = write_json(
            config.OUT_DIR / out_dir / f"{region.code}.json",
            {
                "kind": kind,
                "code": region.code,
                "name": region.full_name,
                "months": months,
                "generatedAt": datetime.now(KST).isoformat(timespec="seconds"),
                "items": items,
            },
        )
        total_bytes += size
        total_deals += len(deals)
        print(
            f"  [{idx}/{len(regions)}] {region.name:6s} 거래 {len(deals):5d} / 항목 {len(items):4d} / {size/1024:6.1f} KB"
        )

    return total_deals, total_bytes, failed


def rebuild_outputs(today_iso: str) -> tuple[dict, list, dict, list[str]]:
    """디스크의 지역 파일 전체로 유형별 요약·검색 인덱스·건수를 재구성한다.

    권역 분할(TARGET_REGIONS 프리픽스) 실행이 전국 요약을 덮어쓰지 않게 하는 핵심.
    돌려주는 stale 은 오늘 갱신되지 않았거나 아예 없는 지역 파일 목록이다.
    """
    all_regions = config.load_regions(filtered=False)
    summaries: dict[str, list[dict]] = {}
    search_index: list[dict] = []  # 시군구별 묶음 (transform.build_search_index)
    disk_counts: dict[str, int] = {}
    stale: list[str] = []

    for kind, (out_dir, _, _) in TRADE_TYPES.items():
        entries: list[dict] = []
        for region in all_regions:
            path = config.OUT_DIR / out_dir / f"{region.code}.json"
            if not path.exists():
                stale.append(f"{kind}/{region.code} {region.name}: 미수집")
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                stale.append(f"{kind}/{region.code} {region.name}: 파일 손상")
                continue
            entries.append(transform.build_region_summary(region, data["items"], data["months"]))
            if kind == "apt":
                # 검색 인덱스는 단지명 검색이 의미 있는 아파트만 담는다 (파일 크기 억제).
                if data["items"]:
                    search_index.append(transform.build_search_index(region, data["items"]))
            if data.get("generatedAt", "")[:10] != today_iso:
                stale.append(f"{kind}/{region.code} {region.name}: {data.get('generatedAt', '?')[:10]} 자료")
        if entries:
            summaries[kind] = entries
            disk_counts[kind] = sum(e["dealCount"] for e in entries)

    return summaries, search_index, disk_counts, stale


def collect_auction(regions, args, session, geocoder) -> tuple[dict | None, int, list[str]]:
    """공매(온비드)는 전국 단위 1회 호출 → 전국 1파일."""
    today = datetime.now(KST).date().isoformat()
    try:
        things = mock.generate_auction(regions) if args.mock else onbid.fetch_all(session)
    except Exception as exc:  # noqa: BLE001
        reason = redact_keys(str(exc))
        print(f"  공매 수집 실패: {reason}", file=sys.stderr)
        return None, 0, [f"auction: {reason}"]

    seen = load_seen()
    items, skipped = transform.build_auction_items(
        things,
        regions,
        lambda r, umd, jibun: geocoder.resolve(r, umd, jibun),
        seen,
        today,
    )
    # seen 키는 물건관리번호 단위 (transform.auction_group_key 와 동일 기준)
    save_seen(seen, {transform.auction_group_key(t) for t in things})

    summary = transform.build_auction_summary(items)
    # 시도별 파일(auction/{시도}.json) + 목록(auction/index.json) — auction_store 참고
    size = auction_store.write(
        {
            "kind": "auction",
            "source": "온비드(한국자산관리공사) 공매",
            "scope": "법원경매 제외 — 공매 물건만 (PRD 3.2-D Phase 1)",
            "generatedAt": datetime.now(KST).isoformat(timespec="seconds"),
            "summary": summary,
            "outOfScopeCount": skipped,
        },
        items,
        write_json,
    )
    print(
        f"  공매 물건 {len(items)}건 (신규 {summary['newCount']}건 / 수집범위 밖 {skipped}건 제외) / {size/1024:.1f} KB"
    )
    return summary, size, []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="부동산 대시보드 데이터 파이프라인")
    parser.add_argument("--mock", action="store_true", help="API 키 없이 합성 데이터 생성")
    parser.add_argument("--regions", default="", help="시군구 코드 콤마 구분 (TARGET_REGIONS 대체)")
    parser.add_argument(
        "--types",
        default=",".join(ALL_TYPES),
        help=f"수집할 유형 콤마 구분 (기본 전체: {','.join(ALL_TYPES)})",
    )
    parser.add_argument("--no-geocode", action="store_true", help="외부 지오코딩 호출 생략")
    parser.add_argument(
        "--tolerate-failures",
        action="store_true",
        help="수집이 전량 실패해도 실패 처리하지 않고 디스크 자료로 조립을 계속한다 (assemble 잡 용)",
    )
    parser.add_argument(
        "--refresh-approx",
        action="store_true",
        help="캐시된 근사 좌표를 정밀 좌표로 재조회 (지오코딩 키를 새로 넣은 직후 1회)",
    )
    parser.add_argument(
        "--no-track",
        action="store_true",
        help="추천 실적·동향 분석 누적 생략 — 권역 수집 잡 용. 전국 조립(assemble)에서 한 번만 갱신한다",
    )
    args = parser.parse_args(argv)

    if args.regions:
        import os

        os.environ["TARGET_REGIONS"] = args.regions

    kinds = [k.strip() for k in args.types.split(",") if k.strip()]
    unknown = [k for k in kinds if k not in ALL_TYPES]
    if unknown:
        print(f"알 수 없는 유형: {unknown}. 가능: {ALL_TYPES}", file=sys.stderr)
        return 2

    started = time.time()
    regions = config.load_regions()
    months = config.rolling_months()
    print(
        f"대상 시군구 {len(regions)}곳 / 롤링 {months[0]}~{months[-1]} / 유형 {','.join(kinds)} / mock={args.mock}"
    )

    session = None
    if not args.mock or not args.no_geocode:
        try:
            import requests

            session = requests.Session()
            session.headers["User-Agent"] = "budongsan-dashboard/0.2 (+github actions)"
        except ImportError:
            if not args.mock:
                print("requests 가 필요하다: pip install -r pipeline/requirements.txt", file=sys.stderr)
                return 2
            print("  [info] requests 미설치 — 지오코딩은 근사 좌표로 대체한다")

    geocoder = Geocoder(
        session=session,
        enabled=not args.no_geocode and session is not None,
        refresh_approx=args.refresh_approx,
    )

    failed: list[str] = []
    total_bytes = 0
    deal_counts: dict[str, int] = {}
    auction_summary: dict | None = None

    for kind in kinds:
        if kind == "auction":
            print("\n[경매·공매] 온비드 공매")
            auction_summary, size, errs = collect_auction(regions, args, session, geocoder)
            total_bytes += size
            failed.extend(errs)
            continue

        print(f"\n[{kind}] 시군구별 수집")
        deals, size, errs = collect_trade_type(kind, regions, months, args, session, geocoder)
        deal_counts[kind] = deals
        total_bytes += size
        failed.extend(errs)

    # 시도한 수집 단위(유형×지역 + 공매)가 전부 실패했을 때만 실패 처리한다.
    # assemble 잡은 --tolerate-failures 로 계속 간다: 공매가 죽어도(러너 IP 차단 등)
    # 권역 아티팩트로 병합된 거래 데이터를 조립·커밋하는 게 우선이다.
    # 0건 가드는 유형 하나만 걸려도 실패 처리한다 — '성공'으로 끝나면 아무도 모른다.
    if any(ZERO_DEAL_REASON in f for f in failed) and not args.tolerate_failures:
        print("\n실거래 0건 가드에 걸렸다. 파이프라인 실패로 처리한다.", file=sys.stderr)
        return 1

    attempted = sum(1 for k in kinds if k in TRADE_TYPES) * len(regions) + (1 if "auction" in kinds else 0)
    if attempted and len(failed) >= attempted and not args.tolerate_failures:
        print("\n수집이 전량 실패했다. 파이프라인 실패로 처리한다.", file=sys.stderr)
        return 1

    geocoder.save()

    # 부분 실행(--types)이 다른 유형의 탭을 꺼버리지 않도록, 활성 여부는
    # '이번에 수집했는가'가 아니라 '산출 파일이 디스크에 있는가'로 판정한다.
    prev_meta = {}
    meta_path = config.OUT_DIR / "meta.json"
    if meta_path.exists():
        try:
            prev_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            prev_meta = {}

    available = {
        k: any((config.OUT_DIR / TRADE_TYPES[k][0]).glob("*.json")) for k in TRADE_TYPES
    }
    # 공매 수집이 실패한 날에도 분할 전 onbid.json 이 남아 있으면 새 형식으로 옮겨 둔다.
    auction_store.migrate_legacy(write_json)
    available["auction"] = auction_store.exists()

    now = datetime.now(KST)
    # 요약·검색인덱스·건수는 이번 실행 결과가 아니라 디스크 파일 전체에서 만든다.
    summaries, search_index, disk_counts, stale = rebuild_outputs(now.date().isoformat())
    merged_auction = auction_summary if auction_summary is not None else prev_meta.get("auction")

    # DATA-05: '데이터 기준일'은 수집 시각 기준. 실거래 신고 지연은 별도 안내한다.
    meta = {
        "generatedAt": now.isoformat(timespec="seconds"),
        "dataAsOf": now.date().isoformat(),
        "months": months,
        "source": "국토교통부 실거래가 공개시스템 · 온비드(한국자산관리공사) (공공데이터포털)",
        "mock": args.mock,
        "regionCount": len(config.load_regions(filtered=False)),
        "collectedTypes": kinds,
        "dealCount": sum(disk_counts.values()),
        "dealCountByType": disk_counts,
        "auction": merged_auction,
        "failedRegions": failed,
        # 오늘 갱신되지 못한(또는 아예 없는) 지역 파일 — 권역 분할 실행의 구멍 감지용.
        "staleCount": len(stale),
        "geocode": {
            "cached": geocoder.hits,
            "lookups": geocoder.lookups,
            "approximated": geocoder.approximated,
            "pendingExact": geocoder.refreshable_count(),
            "retried": geocoder.retried,
            "promoted": geocoder.promoted,
        },
        # 프런트 탭 활성화 여부는 이 값이 결정한다.
        "types": {k: available[k] for k in ALL_TYPES},
    }
    total_bytes += write_json(config.OUT_DIR / "meta.json", meta)

    for kind, summary in summaries.items():
        total_bytes += write_json(
            config.OUT_DIR / "summary" / f"{kind}.json", {"kind": kind, "regions": summary}
        )
    if "apt" in summaries:
        # 초기 지도 로딩용 기본 요약 (아파트 기준) — 기존 경로 유지
        total_bytes += write_json(
            config.OUT_DIR / "summary" / "nation.json", {"regions": summaries["apt"]}
        )
    if search_index:
        total_bytes += write_search_index(search_index)

    # 수익 스크리너 — 실거래(급매 신호)×공매(수익 랭킹). 디스크 전체 기준 재계산.
    from . import screener as screener_mod

    print("\n[스크리너] 급매·공매 수익 기회")
    _, size = screener_mod.build_screener(now.date(), track=not args.no_track)
    total_bytes += size

    # 동향 분석·상승 신호 — 월별 지표를 trend_history.json 에 누적 (전국 조립에서만)
    if not args.no_track and summaries.get("apt"):
        from . import trends as trends_mod

        print("\n[동향] 전국·시도·시군구 동향과 상승 신호")
        try:
            trends_mod.update(
                now.date(),
                summaries["apt"],
                lambda kind, code: _read_json(config.OUT_DIR / kind / f"{code}.json"),
                list(meta.get("months") or months),
            )
        except Exception as exc:  # 분석이 깨져도 데이터 배포는 막지 않는다
            print(f"  [warn] 동향 분석 실패: {exc!r}", file=sys.stderr)

    # 검색 유입용 시군구 정적 페이지 + sitemap (SEO)
    from . import seo as seo_mod

    print("\n[SEO] 시군구 페이지·sitemap")
    seo_mod.build_seo_pages(now.date())

    print(
        f"\n완료: 유형 {len(kinds)} / 거래 {sum(deal_counts.values())} / 산출 {total_bytes/1024:.1f} KB "
        f"/ {time.time()-started:.1f}s"
    )
    if failed:
        print(f"실패 {len(failed)}건 — meta.json 의 failedRegions 참고", file=sys.stderr)
    if stale:
        print(f"미갱신 지역 파일 {len(stale)}건 (오래된 자료로 요약에 포함됨):", file=sys.stderr)
        for line in stale[:20]:
            print(f"  {line}", file=sys.stderr)
        if len(stale) > 20:
            print(f"  … 외 {len(stale)-20}건", file=sys.stderr)
    # 부분 실패는 배포를 막지 않는다. 전량 실패만 실패 처리(위에서 return 1).
    return 0


if __name__ == "__main__":
    sys.exit(main())
