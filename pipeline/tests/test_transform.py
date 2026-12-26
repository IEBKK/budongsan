"""의존성 없이 실행되는 스모크 테스트: python3 -m pipeline.tests.test_transform"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

from .. import geocode, transform
from ..config import Region, region_by_address, rolling_months
from ..sources import molit_apt, molit_commercial, molit_land, onbid

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"

GANGNAM = Region(code="11680", sido="서울특별시", name="강남구", lat=37.5172, lng=127.0473)
REGIONS = [GANGNAM]


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def flat_geo(_deal):
    return (GANGNAM.lat, GANGNAM.lng, "approx")


def region_geo(region, _umd, _jibun):
    return (region.lat, region.lng, "approx")


failures: list[str] = []


def check(label: str, actual, expected) -> None:
    if actual != expected:
        failures.append(f"{label}: expected {expected!r}, got {actual!r}")


def test_apt() -> None:
    deals = molit_apt.parse(fixture("apt_trade_sample.xml"))
    check("[apt] 해제 거래 제외 후 건수", len(deals), 3)
    check("[apt] 콤마 포함 금액 파싱", deals[0].amount, 350000)
    check("[apt] 전용면적 파싱", deals[0].area, 84.98)
    check("[apt] 거래연월", deals[0].ym, "202606")
    check("[apt] 한글 태그 호환 - 단지명", deals[2].name, "은마")
    check("[apt] 한글 태그 호환 - 금액", deals[2].amount, 271500)
    check("[apt] 법정동 공백 제거", deals[2].umd, "대치동")
    check("[apt] 해제건 제외 확인", [d.name for d in deals].count("은마"), 1)

    items = transform.build_trade_items(deals, GANGNAM, flat_geo, kind="apt")
    check("[apt] 집계 항목 수", len(items), 2)
    palace = next(c for c in items if c["name"] == "래미안대치팰리스")
    check("[apt] 거래건수", palace["dealCount"], 2)
    check("[apt] 면적 타입은 실면적으로 분리", len(palace["areas"]), 2)
    check("[apt] ID 결정성", palace["id"], transform.complex_id("11680", "대치동", "670", "래미안대치팰리스"))
    check("[apt] 최근 거래연월", palace["lastYm"], "202606")
    check("[apt] kind", palace["kind"], "apt")
    a85 = next(a for a in palace["areas"] if a["label"] == "84.98")
    check("[apt] 면적별 중위가", a85["medianAmount"], 350000)


def test_commercial() -> None:
    deals = molit_commercial.parse(fixture("commercial_trade_sample.xml"))
    check("[상가] 해제 거래 제외 후 건수", len(deals), 3)
    check("[상가] 건물면적 파싱", deals[0].area, 132.45)
    check("[상가] 건물명 없으면 용도+지번으로 합성", deals[1].name, "업무시설 737")
    check("[상가] 용도지역", deals[0].extra["landUse"], "일반상업지역")
    check("[상가] 대지면적", deals[0].extra["plottageAr"], 48.2)
    check("[상가] 한글 태그 호환 - 용도", deals[2].extra["use"], "제2종근린생활시설")
    check("[상가] 한글 태그 호환 - 금액", deals[2].amount, 41500)

    items = transform.build_trade_items(deals, GANGNAM, flat_geo, kind="commercial")
    check("[상가] 집계 항목 수", len(items), 3)
    check("[상가] kind", items[0]["kind"], "commercial")
    check("[상가] extra 보존", items[0]["extra"].get("landUse") is not None, True)
    # 연속값 면적은 구간으로 묶인다
    office = next(c for c in items if c["name"] == "업무시설 737")
    check("[상가] 면적 구간 라벨", office["areas"][0]["label"], "100~300평")


def test_land() -> None:
    deals = molit_land.parse(fixture("land_trade_sample.xml"))
    check("[토지] 건수", len(deals), 3)
    check("[토지] 거래면적", deals[0].area, 331.4)
    check("[토지] 지목", deals[0].extra["jimok"], "대")
    check("[토지] 지번 미제공", deals[0].jibun, "")
    check("[토지] 표시명 = 법정동 + 지목", deals[0].name, "자곡동 대")
    check("[토지] 지분거래 구분", deals[0].extra["shareType"], "지분")
    check("[토지] 한글 태그 호환 - 지목", deals[2].extra["jimok"], "전")
    check("[토지] 층 개념 없음", deals[0].floor, None)

    items = transform.build_trade_items(deals, GANGNAM, flat_geo, kind="land")
    check("[토지] 법정동×지목 단위로 묶임", len(items), 2)
    daeji = next(c for c in items if c["name"] == "자곡동 대")
    check("[토지] 묶인 거래건수", daeji["dealCount"], 2)
    check("[토지] 면적 범위", (daeji["minArea"], daeji["maxArea"]), (150.0, 331.4))
    # 거래는 최신순 정렬 → 지분거래(6월)는 7월 건 뒤에 온다
    check("[토지] 거래 최신순 정렬", [d["ym"] for d in daeji["deals"]], ["202607", "202606"])
    check("[토지] 지분거래 표시 보존", [d.get("share") for d in daeji["deals"]], [None, "지분"])


def test_auction() -> None:
    things = onbid.parse(fixture("onbid_sample.xml"))
    check("[공매] 주소 없는 건 제외", len(things), 2)
    seoul = things[0]
    check("[공매] 물건키", seoul.key, "2026-01001-001-1")
    check("[공매] PNU -> 지번 복원", seoul.address, "서울특별시 강남구 역삼동 725-10")
    check("[공매] 최저가", seoul.min_bid, 612000000)
    check("[공매] 감정가", seoul.appraisal, 1200000000)
    check("[공매] 최저가율", seoul.bid_rate, 51.0)
    check("[공매] 유찰횟수", seoul.fail_count, 3)
    check("[공매] 마감일시 ISO 변환", seoul.close_at, "2026-09-09T17:00")

    seen: dict[str, str] = {}
    items, skipped = transform.build_auction_items(things, REGIONS, region_geo, seen, "2026-08-30")
    check("[공매] seed 범위 밖(부산) 제외", skipped, 1)
    check("[공매] 남은 항목", len(items), 1)
    check("[공매] 원 -> 만원 변환", items[0]["minBid"], 61200)
    check("[공매] 법정동 추출", items[0]["umd"], "역삼동")
    check("[공매] 첫 관측이므로 NEW", items[0]["isNew"], True)

    # 다음 날 같은 물건을 다시 보면 NEW 가 아니어야 한다
    items2, _ = transform.build_auction_items(things, REGIONS, region_geo, seen, "2026-08-31")
    check("[공매] 이미 본 물건은 NEW 아님", items2[0]["isNew"], False)
    check("[공매] 최초 관측일 유지", items2[0]["firstSeen"], "2026-08-30")

    summary = transform.build_auction_summary(items)
    check("[공매] 요약 건수", summary["count"], 1)
    check("[공매] 평균 최저가율", summary["avgBidRate"], 51.0)


def test_shared() -> None:
    check("롤링 3개월 경계(연도 넘김)", rolling_months(date(2026, 1, 15)), ["202511", "202512", "202601"])
    check("평단가 계산", transform.price_per_pyeong(350000, 84.98), round(350000 / (84.98 / 3.3058), 1))
    check("중위값 짝수개", transform.median([1, 3, 5, 9]), 4)
    check("면적 구간 - 소형", transform.bucket_label(30.0), "10평 미만")
    check("면적 구간 - 대형", transform.bucket_label(1200.0), "300평 이상")
    check("주소->시군구 매칭", region_by_address(REGIONS, "서울 강남구 역삼동 1").name, "강남구")
    check("주소->시군구 미매칭", region_by_address(REGIONS, "부산광역시 해운대구 우동"), None)


def test_geocode_retry() -> None:
    today = date(2026, 11, 27)
    g = geocode.Geocoder(session=None, enabled=True, retry_budget=2, today=today)
    g.cache = {
        "11680|역삼동|1": {"lat": 1.0, "lng": 1.0, "geo": "approx"},                        # tried 없음 → 대상
        "11680|역삼동|2": {"lat": 1.0, "lng": 1.0, "geo": "approx", "tried": "2026-11-20"},  # 쿨다운 중
        "11680|역삼동|3": {"lat": 1.0, "lng": 1.0, "geo": "approx", "tried": "2026-10-01"},  # 30일 경과 → 대상
        "11680|역삼동|4": {"lat": 1.0, "lng": 1.0, "geo": "approx"},                        # 예산 소진
        "11680|역삼동|5": {"lat": 2.0, "lng": 2.0, "geo": "exact"},
    }
    asked: list[str] = []

    def fake_lookup(address: str):
        asked.append(address)
        return (37.5, 127.0) if address.endswith(" 1") else None

    g._lookup = fake_lookup
    results = {j: g.resolve(GANGNAM, "역삼동", j) for j in "12345"}
    check("재조회 대상만 질의", [a.rsplit(" ", 1)[1] for a in asked], ["1", "3"])
    check("재조회 성공 → exact 승격", results["1"], (37.5, 127.0, "exact"))
    check("쿨다운 항목은 캐시값 유지", results["2"][2], "approx")
    check("재조회 실패 → tried 갱신", g.cache["11680|역삼동|3"].get("tried"), "2026-11-27")
    check("예산 소진 항목은 tried 없음 유지", "tried" in g.cache["11680|역삼동|4"], False)
    check("재조회·승격 카운트", (g.retried, g.promoted), (2, 1))

    off = geocode.Geocoder(session=None, enabled=False, today=today)
    off.cache = {"11680|역삼동|1": {"lat": 1.0, "lng": 1.0, "geo": "approx"}}
    off._lookup = fake_lookup
    asked.clear()
    off.resolve(GANGNAM, "역삼동", "1")
    check("지오코딩 비활성이면 재조회 안 함", asked, [])


def test_zero_deal_guard() -> None:
    from .. import build
    from ..sources import common

    check("전 지역 0건 → 의심", build.zero_deal_suspicious(36, 0, False), True)
    check("거래 있으면 통과", build.zero_deal_suspicious(36, 1, False), False)
    check("지역이 적으면 판정 보류", build.zero_deal_suspicious(2, 0, False), False)
    check("모의 실행은 제외", build.zero_deal_suspicious(36, 0, True), False)

    envelope = ('<?xml version="1.0" encoding="UTF-8"?><OpenAPI_ServiceResponse><cmmMsgHeader>'
                '<errMsg>HTTP_ERROR</errMsg><returnAuthMsg>HTTP 에러</returnAuthMsg>'
                '<returnReasonCode>04</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>')
    try:
        molit_apt.parse(envelope)
        check("게이트웨이 오류 봉투 → 예외", "통과", "MolitError")
    except common.MolitError as exc:
        check("게이트웨이 오류 봉투 → 예외", "returnReasonCode=04" in str(exc), True)

    saved = dict(common.EMPTY_DIAG)
    try:
        common.EMPTY_DIAG.update(empty_pages=0, raw_items_dropped=0, sample="", sample_kind="")
        common._note_empty("<response><header><resultCode>000</resultCode></header><body><items/></body></response>")
        check("빈 응답 표본 기록", common.EMPTY_DIAG["sample_kind"], "no-items")
        common._note_empty("<response><body><items><item><newAmt>1</newAmt></item></items></body></response>")
        check("파싱 탈락 표본 우선", common.EMPTY_DIAG["sample_kind"], "items-dropped")
        check("탈락 item 태그 기록", "newAmt" in common.EMPTY_DIAG["sample"], True)
        check("빈 페이지 카운트", common.EMPTY_DIAG["empty_pages"], 2)
    finally:
        common.EMPTY_DIAG.clear()
        common.EMPTY_DIAG.update(saved)


def test_search_index() -> None:
    import json
    import tempfile
    from .. import build, config

    complexes = [{"id": "abc", "name": "래미안", "umd": "역삼동", "lat": 37.1234567, "lng": 127.7654321}]
    g = transform.build_search_index(GANGNAM, complexes)
    check("검색 묶음 시군구", (g["c"], g["r"]), ("11680", "강남구"))
    check("검색 항목 배열·좌표 5자리", g["items"], [["abc", "래미안", "역삼동", 37.12346, 127.76543]])

    busan = Region(code="26350", sido="부산광역시", name="해운대구", lat=35.16, lng=129.16)
    saved = config.OUT_DIR
    with tempfile.TemporaryDirectory() as tmp:
        try:
            config.OUT_DIR = Path(tmp)
            (Path(tmp) / "search").mkdir()
            (Path(tmp) / "search" / "99.json").write_text("{}")  # 사라진 시도의 낡은 파일
            (Path(tmp) / "search-index.json").write_text("{}")  # 분할 전 단일 파일
            build.write_search_index([g, transform.build_search_index(busan, complexes * 2)])
            files = sorted(f.name for f in (Path(tmp) / "search").glob("*.json"))
            check("시도별 파일 + 목록", files, ["11.json", "26.json", "index.json"])
            manifest = json.loads((Path(tmp) / "search" / "index.json").read_text())
            check("목록 내용", manifest, {"count": 3, "shards": [{"k": "11", "n": 1}, {"k": "26", "n": 2}]})
            check("분할 전 단일 파일 제거", (Path(tmp) / "search-index.json").exists(), False)
        finally:
            config.OUT_DIR = saved


def test_auction_shards() -> None:
    import json
    import tempfile
    from .. import auction_store, build, config

    def thing(i: int, code: str, lat: float, lng: float) -> dict:
        return {"id": f"a{i:03d}", "regionCode": code, "lat": lat, "lng": lng, "name": "x" * 40}

    # 경기(41) 20건은 남북으로 길게, 서울(11) 2건
    items = [thing(i, "41000", 37.0 + i * 0.05, 127.0) for i in range(20)]
    items += [thing(100 + i, "11000", 37.5, 127.0) for i in range(2)]
    saved = config.OUT_DIR
    with tempfile.TemporaryDirectory() as tmp:
        try:
            config.OUT_DIR = Path(tmp)
            (Path(tmp) / "auction").mkdir()
            (Path(tmp) / "auction" / "onbid.json").write_text("{}")  # 분할 전 단일 파일
            # 경기 20건 ≈ 1.4KB → 기준 900B 면 4덩어리(5건씩), 서울은 그대로
            auction_store.write({"kind": "auction"}, items, build.write_json, max_bytes=900)
            idx = json.loads((Path(tmp) / "auction" / "index.json").read_text())
            check("[공매 분할] 파일 키", [s["k"] for s in idx["shards"]], ["11", "41-1", "41-2", "41-3", "41-4"])
            check("[공매 분할] 건수 보존", (idx["count"], sum(s["n"] for s in idx["shards"])), (22, 22))
            check("[공매 분할] 남쪽부터 연속 구간", idx["shards"][1]["b"], [37.0, 127.0, 37.2, 127.0])
            check("[공매 분할] 단일 파일 제거", (Path(tmp) / "auction" / "onbid.json").exists(), False)
            check("[공매 분할] 다시 읽기", sorted(i["id"] for i in auction_store.read_items()),
                  sorted(i["id"] for i in items))
        finally:
            config.OUT_DIR = saved


def test_stale_regions() -> None:
    import json
    import os
    import tempfile
    from .. import config
    from ..scripts import stale_regions

    saved_out, saved_env = config.OUT_DIR, os.environ.get("TARGET_REGIONS")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            config.OUT_DIR = Path(tmp)
            os.environ["TARGET_REGIONS"] = "11680"  # 강남구 하나만
            for kind in ("apt", "commercial", "land"):
                (Path(tmp) / kind).mkdir()
            write = lambda kind, at: (Path(tmp) / kind / "11680.json").write_text(json.dumps({"generatedAt": at}))
            write("apt", "2026-12-19T06:00:00+09:00")
            write("commercial", "2026-12-18T08:40:00+09:00")
            # land 는 파일 없음
            stale = stale_regions.stale_files("2026-12-19")
            check("[보충] 미갱신 판정", [x.split(" ")[0] for x in stale], ["commercial/11680", "land/11680"])
            write("commercial", "2026-12-19T06:00:00+09:00")
            write("land", "2026-12-19T06:00:00+09:00")
            check("[보충] 모두 오늘 자료", stale_regions.stale_files("2026-12-19"), [])
        finally:
            config.OUT_DIR = saved_out
            if saved_env is None:
                os.environ.pop("TARGET_REGIONS", None)
            else:
                os.environ["TARGET_REGIONS"] = saved_env


def test_pick_tracker() -> None:
    from .. import tracker

    regions = tracker.region_index([{"code": "41410", "sido": "경기도", "name": "군포시"}])
    deal = lambda ym, day, amt, area=84.92: {"ym": ym, "day": day, "amount": amt, "area": area}
    trade = {
        "months": ["202610", "202611", "202612"],
        "items": [{"name": "솔파크", "umd": "당정동", "deals": [
            deal("202610", 26, 32500), deal("202611", 1, 51000), deal("202611", 5, 52000),
        ]}],
    }
    files = {("apt", "41410"): trade}
    load = lambda kind, code: files.get((kind, code))
    urgent = {"kind": "apt", "kindLabel": "아파트 급매", "title": "솔파크", "sub": "경기도 군포시 당정동 · 84.92㎡ 4층",
              "metrics": [["거래가", "3.25억"], ["시세 기준", "5.14억"], ["거래일", "2026.10.26"]],
              "lat": 37.3, "lng": 126.9}
    auction = {"kind": "auction", "kindLabel": "공매", "title": "상가 101호", "sub": "",
               "analysis": {"evidence": [["관리번호", "2026-0001-000001"]]}, "lat": 37.5, "lng": 127.0}
    lot = {"name": "상가 101호", "extra": {"mgmtNo": "2026-0001-000001"}, "minBid": 5000, "appraisal": 10000,
           "bidRate": 50.0, "failCount": 3, "status": "입찰준비중", "closeAt": "2026-12-10T17:00"}
    state = {"version": 1, "picks": {}}
    d0 = date(2026, 12, 1)
    n = tracker.register(state, [urgent, auction], "apt", d0, regions, load, tracker.auction_index([lot]))
    check("[실적] 등록", n, 2)
    rec = state["picks"]["2026-12-01|apt"]
    check("[실적] 지역 코드·면적", (rec["regionCode"], rec["area"], rec["amount"]), ("41410", 84.92, 32500.0))
    check("[실적] 추천 당시 거래는 표본 제외", len(rec["known"]), 3)
    check("[실적] 같은 날 재실행은 그대로", tracker.register(state, [urgent], "apt", d0, regions, load, {}), 0)

    # 새 거래 1건 — 아직 판정 보류
    trade["items"][0]["deals"].append(deal("202612", 3, 50000))
    tracker.observe_urgent(state, load, date(2026, 12, 8))
    check("[실적] 새 거래 1건은 대기", tracker._urgent_view(rec)["status"], "pending")
    # 2건째 — 중위 49,500 → 격차 유지율 (49500-32500)/(51400-32500) = 90%
    trade["items"][0]["deals"].append(deal("202612", 9, 49000))
    tracker.observe_urgent(state, load, date(2026, 12, 15))
    v = tracker._urgent_view(rec)
    check("[실적] 할인 확인", (v["status"], v["followN"], v["retention"]), ("confirmed", 2, 90))
    # 추천 거래가 창 안에서 사라지면 계약 해제
    trade["items"][0]["deals"] = [x for x in trade["items"][0]["deals"] if x["amount"] != 32500]
    tracker.observe_urgent(state, load, date(2026, 12, 16))
    check("[실적] 계약 해제", tracker._urgent_view(rec)["status"], "cancelled")

    a = state["picks"]["2026-12-01|auction"]
    tracker.observe_auction(state, tracker.auction_index([lot]), d0)
    tracker.observe_auction(state, tracker.auction_index([{**lot, "minBid": 4500, "failCount": 4}]), date(2026, 12, 5))
    check("[실적] 공매 유찰 이력", [o[1:3] for o in a["obs"]], [[5000, 3], [4500, 4]])
    tracker.observe_auction(state, {"other": lot}, date(2026, 12, 8))
    check("[실적] 마감 전 사라짐 → 취소 추정", tracker._auction_view(a)["status"], "withdrawn")
    tracker.observe_auction(state, tracker.auction_index([{**lot, "minBid": 4500, "failCount": 4}]), date(2026, 12, 9))
    check("[실적] 다시 나타나면 진행 중", tracker._auction_view(a)["status"], "open")
    tracker.observe_auction(state, {"other": lot}, date(2026, 12, 11))
    v = tracker._auction_view(a)
    check("[실적] 마감 뒤 사라짐 → 낙찰 추정", (v["status"], v["extraFails"], v["lastRate"]), ("closed", 1, 45.0))
    perf = tracker.build_performance(state, date(2026, 12, 16))
    check("[실적] 요약 집계", (perf["total"], perf["urgent"]["cancelled"], perf["auction"]["closed"]), (2, 1, 1))


def test_trends() -> None:
    import math
    from datetime import date

    from pipeline import trends

    def apt_doc(prices):  # prices: {ym: [가격(84㎡)]}
        deals = [{"ym": ym, "amount": a, "area": 84.0} for ym, v in prices.items() for a in v]
        return {"items": [{"id": "c1", "deals": deals}, {"id": "c2", "deals": deals},
                          {"id": "c3", "deals": deals}]}

    months = ["202609", "202610", "202611"]
    w = trends.region_window({"apt": apt_doc({"202609": [100000], "202610": [110000], "202611": [110000]})}, months)
    check("[동향] 동일 단지 변동 10%", round(100 * (math.exp(w["pairs"]["202610"]["chg"]) - 1), 1), 10.0)
    check("[동향] 보합 0%", w["pairs"]["202611"]["chg"], 0.0)
    check("[동향] 비교 칸 수", w["pairs"]["202610"]["n"], 3)
    check("[동향] 거래량", w["apt"]["202610"]["count"], 3)
    few = trends.region_window({"apt": {"items": [{"id": "c1", "deals": [
        {"ym": "202609", "amount": 1, "area": 1}, {"ym": "202610", "amount": 2, "area": 1}]}]}}, months)
    check("[동향] 칸 3개 미만이면 변동 없음", few["pairs"]["202610"]["chg"], None)

    # 창 밖 달은 보존, 창 안 달은 덮어쓰기
    h = {"version": 1, "regions": {}, "predictions": {}}
    trends.merge_window(h, "11110", {"apt": {"202608": {"count": 5}}, "pairs": {"202608": {"chg": 0.1, "n": 9}}})
    trends.merge_window(h, "11110", w)
    check("[동향] 창 밖 달 보존", h["regions"]["11110"]["pairs"]["202608"]["n"], 9)
    check("[동향] 창 안 달 갱신", h["regions"]["11110"]["pairs"]["202610"]["n"], 3)

    # 점수·채점: 자체 모멘텀이 클수록 다음 달도 더 오르는 가상 데이터
    h = {"version": 1, "regions": {}, "predictions": {}}
    regions = []
    for i in range(40):
        code = f"{10000 + i}"
        regions.append({"code": code, "sido": "가도", "name": f"구{i}", "lat": 36 + i * 0.5, "lng": 127.0})
        m = (i - 20) / 1000
        h["regions"][code] = {"apt": {ym: {"count": 30} for ym in ["202609", "202610", "202611", "202612"]},
                              "pairs": {"202610": {"chg": m, "n": 20}, "202611": {"chg": m, "n": 20},
                                        "202612": {"chg": m, "n": 20}}}
    pay = trends.build_payload(h, date(2026, 12, 15), regions)
    check("[동향] 신호 달 = 지난 달", pay["signalMonth"], "202611")
    top = min(pay["regions"], key=lambda r: r["rank"] or 999)
    check("[동향] 1위 = 모멘텀 최대", top["code"], "10039")
    check("[동향] 상위 등급", top["tier"], "strong")
    t = [x for x in pay["track"] if x["signalYm"] == "202611"][0]
    check("[동향] 채점 상위20% 상승", t["topUp"], 100.0)
    check("[동향] 채점 하위20% 상승", t["botUp"], 0.0)
    check("[동향] 순위 상관 1", t["ic"], 1.0)
    check("[동향] 예측 기록 저장", "202611" in h["predictions"], True)
    check("[동향] 전국 지수 기준 100", pay["nation"][0]["index"], 100.0)


def main() -> int:
    for fn in (test_apt, test_commercial, test_land, test_auction, test_shared, test_geocode_retry,
               test_zero_deal_guard, test_search_index, test_auction_shards,
               test_stale_regions, test_pick_tracker, test_trends):
        fn()
    if failures:
        print(f"FAIL ({len(failures)}건)")
        for f in failures:
            print("  -", f)
        return 1
    print("OK - 모든 단언 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
