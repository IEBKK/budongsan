"""오늘의 추천 실적 추적 — 추천한 물건이 그 뒤 어떻게 됐는지 매일 관찰해 누적한다.

상태는 pipeline/cache/pick_tracker.json(커밋 대상), 웹 산출물은 performance.json.

급매(아파트·상가·토지) — '그 가격이 정말 시세보다 쌌나'를 이후 실거래로 검증한다.
  · 아파트: 같은 단지·같은 전용면적, 상가·토지: 같은 물건(건물 / 법정동×지목)의 ㎡당 단가
  · 표본은 '추천 당시 데이터에 없던 새 거래'만 쓴다. 추천 시점에 이미 시세 계산에 들어간
    거래를 다시 쓰면 검증이 순환 논리가 된다.
  · 격차 유지율 = (새 거래 중위값 − 추천가) / (당시 시세 − 추천가).
    새 거래 2건 이상에서 유지율 50% 이상이면 '할인 확인', 0~50% '약한 확인',
    0 미만(새 거래가 추천가보다도 낮음)이면 '시세 하락'. 그 전에는 '검증 대기'.
  · 추천 거래가 수집 창(최근 3개월) 안에 있는데 데이터에서 사라지면 '계약 해제'
    (국토부는 해제 신고된 거래를 해제여부로 표시하고, 파이프라인은 해제분을 뺀다).

공매 — 같은 물건관리번호를 매일 목록에서 찾는다.
  · 목록에 있으면 '진행 중'. 유찰 횟수·최저가 변화를 이력으로 남긴다.
  · 입찰 마감 뒤 목록에서 빠지면 '낙찰 추정', 마감 전에 빠지면 '취소·철회 추정'.
    (현재 쓰는 목록 API 는 낙찰가를 주지 않는다. 입찰결과 API(data.go.kr 15157252)를
    신청하면 실제 낙찰가·입찰자 수로 바꿀 수 있다.)
  · 빠졌던 물건이 다시 나타나면(다음 회차 공고) 다시 '진행 중'으로 되돌린다.
"""
from __future__ import annotations

import json
import re
from datetime import date
from statistics import median
from typing import Callable, Iterable

from . import config

TRACK_PATH = config.CACHE_DIR / "pick_tracker.json"
URGENT_TRACK_DAYS = 90    # 급매는 이 기간 동안 후속 거래를 모은다
AUCTION_TRACK_DAYS = 180  # 공매는 종결되거나 이 기간이 지나면 관찰을 멈춘다
CONFIRM_RETENTION = 0.5   # 시세 격차를 이만큼 이상 유지하면 '할인 확인'
MIN_FOLLOW = 2            # 판정에 필요한 새 거래 수
LIST_DAYS = 365           # 웹에 내보내는 개별 추천 목록 범위

URGENT_KINDS = ("apt", "commercial", "land")
STATUS_LABEL = {
    "pending": "검증 대기",
    "confirmed": "할인 확인",
    "weak": "약한 확인",
    "refuted": "시세 하락",
    "cancelled": "계약 해제",
    "open": "진행 중",
    "closed": "낙찰 추정",
    "withdrawn": "취소·철회 추정",
}

TradeLoader = Callable[[str, str], "dict | None"]


# ── 상태 파일 ──────────────────────────────────────────────

def load_state() -> dict:
    if TRACK_PATH.exists():
        try:
            st = json.loads(TRACK_PATH.read_text(encoding="utf-8"))
            if isinstance(st.get("picks"), dict):
                return st
        except json.JSONDecodeError:
            pass
    return {"version": 1, "picks": {}}


def save_state(state: dict) -> None:
    TRACK_PATH.parent.mkdir(parents=True, exist_ok=True)
    TRACK_PATH.write_text(
        json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        encoding="utf-8",
    )


# ── 도움 함수 ──────────────────────────────────────────────

def region_index(summary_regions: Iterable[dict]) -> dict[str, str]:
    """'충청북도 단양군'·'단양군' 같은 이름 → 시군구 코드."""
    idx: dict[str, str] = {}
    for r in summary_regions:
        idx[f"{r['sido']} {r['name']}"] = r["code"]
        idx.setdefault(r["name"], r["code"])
        idx.setdefault(r["sido"], r["code"])  # 세종처럼 시도=시군구인 경우
    return idx


def _split_sub(sub: str, regions: dict[str, str]) -> tuple[str, str, str]:
    """'경기도 군포시 당정동 · 84.92㎡ 4층' → (지역명, 읍면동, 코드). 가장 긴 지역명 접두어로 자른다."""
    head = sub.split(" · ")[0]
    best = ""
    for name in regions:
        if head.startswith(name + " ") and len(name) > len(best):
            best = name
    if not best:
        return "", head, ""
    return best, head[len(best) + 1:], regions[best]


def _dkey(ym: str, day: int) -> str:
    return f"{ym}{int(day):02d}"


def _dealt_key(dealt_at: str) -> str:
    """'2026.10.26' → '20261026'"""
    return dealt_at.replace(".", "")


def _pick_mgmt_no(pick: dict) -> str:
    for row in (pick.get("analysis") or {}).get("evidence") or []:
        if len(row) >= 2 and row[0] == "관리번호":
            return str(row[1])
    return ""


def _parse_eok(text: str) -> float | None:
    m = re.match(r"\s*([\d.]+)억", text or "")
    return float(m.group(1)) * 10000 if m else None


def _metric(pick: dict, label: str) -> str:
    for row in pick.get("metrics") or []:
        if row[0] == label:
            return str(row[1])
    return ""


def auction_index(items: Iterable[dict]) -> dict[str, dict]:
    """물건관리번호 → 대표 항목 (같은 번호가 여럿이면 마감이 가장 늦은 것)."""
    out: dict[str, dict] = {}
    for it in items:
        no = (it.get("extra") or {}).get("mgmtNo") or it.get("key") or ""
        if not no:
            continue
        cur = out.get(no)
        if cur is None or (it.get("closeAt") or "") > (cur.get("closeAt") or ""):
            out[no] = it
    return out


def _find_item(file: dict | None, rec: dict) -> dict | None:
    if not file:
        return None
    cands = [it for it in file.get("items", []) if it.get("name") == rec["complex"]]
    if len(cands) > 1 and rec.get("umd"):
        same = [it for it in cands if it.get("umd") == rec["umd"]]
        cands = same or cands
    return cands[0] if cands else None


def _band_deals(item: dict, rec: dict) -> list[dict]:
    """비교 대상 거래 — 아파트는 같은 전용면적, 상가·토지는 같은 물건의 지분 아닌 거래."""
    deals = item.get("deals", [])
    if rec["kind"] == "apt":
        return [d for d in deals if abs(float(d.get("area") or 0) - rec["area"]) < 0.01]
    return [d for d in deals if d.get("area") and d["area"] > 0 and not d.get("share")]


def _deal_id(d: dict) -> str:
    return f"{_dkey(d['ym'], d['day'])}:{float(d['amount']):g}:{float(d['area']):g}"


def _value(rec: dict, amount: float, area: float) -> float:
    """비교 기준값 — 아파트는 거래가, 상가·토지는 ㎡당 단가."""
    return amount if rec["kind"] == "apt" else amount / area


# ── 등록 ──────────────────────────────────────────────────

def register(
    state: dict,
    picks: list[dict],
    coach_kind: str | None,
    day: date,
    regions: dict[str, str],
    load_trade: TradeLoader,
    auction_by_no: dict[str, dict],
    raws: dict[str, dict] | None = None,
) -> int:
    """그날의 추천을 추적 대상으로 올린다. 같은 날 재실행은 같은 물건이면 그대로 둔다."""
    added = 0
    for p in picks:
        kind = p.get("kind")
        pid = f"{day.isoformat()}|{kind}"
        rec = {
            "id": pid,
            "date": day.isoformat(),
            "kind": kind,
            "kindLabel": p.get("kindLabel", ""),
            "title": p.get("title", ""),
            "sub": p.get("sub", ""),
            "lat": p.get("lat"),
            "lng": p.get("lng"),
            "coach": coach_kind == kind,
            "headline": p.get("headline", ""),
        }
        raw = (raws or {}).get(kind)
        if kind in URGENT_KINDS:
            region, umd, code = _split_sub(rec["sub"], regions)
            area_m = re.search(r"·\s*([\d.]+)㎡", rec["sub"])
            dealt = _metric(p, "거래일")
            if not (code and area_m and dealt):
                continue
            rec.update(
                regionName=region, regionCode=code, umd=raw["umd"] if raw else umd,
                complex=raw["complex"] if raw else rec["title"],
                area=float(raw["area"]) if raw else float(area_m.group(1)),
                dealtAt=_dealt_key(dealt),
            )
            amount = float(raw["amount"]) if raw else _parse_eok(_metric(p, "거래가"))
            ref = float(raw["median"]) if raw else _parse_eok(_metric(p, "시세 기준"))
            # 지표 문자열(억 단위 반올림) 대신 그날 데이터에서 정확한 거래를 찾는다.
            item = _find_item(load_trade(kind, code), rec)
            if item and not raw:
                same_day = [
                    d for d in _band_deals(item, rec)
                    if _dkey(d["ym"], d["day"]) == rec["dealtAt"]
                    and abs(float(d["area"]) - rec["area"]) < 0.01
                ]
                if same_day and amount is not None:
                    amount = float(min(same_day, key=lambda d: abs(d["amount"] - amount))["amount"])
            if amount is None or ref is None or amount <= 0:
                continue
            rec.update(amount=amount, median=ref, follow=[], cancelled=False,
                       known=sorted({_deal_id(d) for d in _band_deals(item, rec)}) if item else [])
        elif kind == "auction":
            no = (raw or {}).get("mgmtNo") or _pick_mgmt_no(p)
            if not no:
                # 초기 추천(상세 분석 도입 전)은 관리번호가 없어 물건명으로 찾는다.
                hits = [k for k, v in auction_by_no.items() if v.get("name") == rec["title"]]
                no = hits[0] if len(hits) == 1 else ""
            it = auction_by_no.get(no)
            if not no:
                continue
            src = it or {}
            rec.update(
                mgmtNo=no,
                category=src.get("category") or (raw or {}).get("category", ""),
                appraisal=src.get("appraisal") or (raw or {}).get("appraisal"),
                minBid=src.get("minBid") or (raw or {}).get("minBid"),
                bidRate=src.get("bidRate") or (raw or {}).get("bidRate"),
                failCount=src.get("failCount", (raw or {}).get("failCount", 0)),
                closeAt=src.get("closeAt") or (raw or {}).get("closeAt", ""),
                obs=[],
                goneAt=None,
            )
        else:
            continue
        old = state["picks"].get(pid)
        if old and old.get("title") == rec["title"] and old.get("sub") == rec["sub"]:
            old["coach"] = rec["coach"]
            continue
        state["picks"][pid] = rec
        added += 1
    return added


# ── 관찰 ──────────────────────────────────────────────────

def observe_auction(state: dict, auction_by_no: dict[str, dict], day: date) -> None:
    today = day.isoformat()
    for rec in state["picks"].values():
        if rec["kind"] != "auction" or rec["date"] > today:
            continue
        if (day - date.fromisoformat(rec["date"])).days > AUCTION_TRACK_DAYS:
            continue
        it = auction_by_no.get(rec["mgmtNo"])
        if it is None:
            if not rec.get("goneAt"):
                rec["goneAt"] = today
            continue
        rec["goneAt"] = None  # 다음 회차로 다시 올라온 경우
        snap = [it.get("minBid"), it.get("failCount", 0), it.get("status", ""), (it.get("closeAt") or "")[:16]]
        if not rec["obs"] or rec["obs"][-1][1:] != snap:
            rec["obs"].append([today, *snap])
        rec["lastSeen"] = today


def observe_urgent(state: dict, load_trade: TradeLoader, day: date) -> None:
    today = day.isoformat()
    for rec in state["picks"].values():
        if rec["kind"] not in URGENT_KINDS or rec["date"] > today:
            continue
        if (day - date.fromisoformat(rec["date"])).days > URGENT_TRACK_DAYS:
            continue
        file = load_trade(rec["kind"], rec["regionCode"])
        item = _find_item(file, rec)
        if item is None:
            continue
        deals = _band_deals(item, rec)
        known = set(rec.get("known") or [])
        seen = {tuple(f) for f in rec["follow"]}
        pick_present = False
        for d in deals:
            k = _dkey(d["ym"], d["day"])
            if k == rec["dealtAt"] and abs(float(d["amount"]) - rec["amount"]) < 1 \
                    and abs(float(d["area"]) - rec["area"]) < 0.01:
                pick_present = True
                continue
            if _deal_id(d) in known:
                continue  # 추천 당시 이미 알려진 거래 — 검증 표본이 아니다
            row = (k, float(d["amount"]), float(d["area"]))
            if row not in seen:
                seen.add(row)
                rec["follow"].append(list(row))
        rec["follow"].sort()
        # 추천 거래의 달이 아직 수집 창 안인데 사라졌다면 해제 신고된 것
        months = (file or {}).get("months") or []
        if rec["dealtAt"][:6] in months:
            rec["cancelled"] = not pick_present
        rec["lastSeen"] = today


# ── 판정·요약 ─────────────────────────────────────────────

def _urgent_view(rec: dict) -> dict:
    pick_v = _value(rec, rec["amount"], rec["area"])
    ref_v = _value(rec, rec["median"], rec["area"])
    vals = [_value(rec, a, ar) for _, a, ar in rec["follow"]]
    out = {"followN": len(vals)}
    if vals:
        fm = median(vals)
        out.update(followMedian=round(fm, 1), premium=round((fm / pick_v - 1) * 100, 1),
                   vsRef=round((fm / ref_v - 1) * 100, 1))
        if ref_v > pick_v:
            out["retention"] = round((fm - pick_v) / (ref_v - pick_v) * 100)
    if rec.get("cancelled"):
        status = "cancelled"
    elif len(vals) < MIN_FOLLOW or "retention" not in out:
        status = "pending"
    else:
        r = out["retention"] / 100
        status = "confirmed" if r >= CONFIRM_RETENTION else ("weak" if r >= 0 else "refuted")
    out["status"] = status
    unit = "만/㎡" if rec["kind"] != "apt" else ""
    out["pickValue"] = round(pick_v, 1)
    out["refValue"] = round(ref_v, 1)
    out["unit"] = unit
    return out


def _auction_view(rec: dict) -> dict:
    obs = rec.get("obs") or []
    last = obs[-1] if obs else None
    close = (last[4] if last else rec.get("closeAt") or "")[:10]
    gone = rec.get("goneAt")
    if gone:
        status = "closed" if close and close <= gone else "withdrawn"
    else:
        status = "open"
    first_fail = rec.get("failCount") or 0
    last_bid = last[1] if last else rec.get("minBid")
    appraisal = rec.get("appraisal") or 0
    out = {
        "status": status,
        "pickBid": rec.get("minBid"),
        "pickRate": rec.get("bidRate"),
        "lastBid": last_bid,
        "lastRate": round(last_bid / appraisal * 100, 1) if appraisal and last_bid else None,
        "extraFails": max(0, (last[2] if last else first_fail) - first_fail),
        "closeAt": close,
        "goneAt": gone,
        "lastStatus": last[3] if last else "",
    }
    if gone:
        out["days"] = (date.fromisoformat(gone) - date.fromisoformat(rec["date"])).days
    return out


def _pct(n: int, d: int) -> float | None:
    return round(n / d * 100, 1) if d else None


def build_performance(state: dict, day: date) -> dict:
    recs = sorted(state["picks"].values(), key=lambda r: (r["date"], r["kind"]), reverse=True)
    rows = []
    for r in recs:
        view = _urgent_view(r) if r["kind"] in URGENT_KINDS else _auction_view(r)
        rows.append((r, view))

    urgent = [(r, v) for r, v in rows if r["kind"] in URGENT_KINDS]
    auction = [(r, v) for r, v in rows if r["kind"] == "auction"]

    def urgent_stats(items):
        cnt = {s: 0 for s in ("confirmed", "weak", "refuted", "cancelled", "pending")}
        ret = []
        for _, v in items:
            cnt[v["status"]] += 1
            if v["status"] in ("confirmed", "weak", "refuted"):
                ret.append(v["retention"])
        judged = cnt["confirmed"] + cnt["weak"] + cnt["refuted"] + cnt["cancelled"]
        return {
            "n": len(items), "judged": judged, **cnt,
            "confirmRate": _pct(cnt["confirmed"], judged),
            "holdRate": _pct(cnt["confirmed"] + cnt["weak"], judged),
            "medianRetention": round(median(ret)) if ret else None,
        }

    a_cnt = {s: 0 for s in ("open", "closed", "withdrawn")}
    extra, days_to, pick_rates, last_rates = [], [], [], []
    for _, v in auction:
        a_cnt[v["status"]] += 1
        extra.append(v["extraFails"])
        if v.get("days") is not None and v["status"] == "closed":
            days_to.append(v["days"])
        if v.get("pickRate") is not None and v.get("lastRate") is not None:
            pick_rates.append(v["pickRate"])
            last_rates.append(v["lastRate"])

    monthly: dict[str, dict] = {}
    for r, v in rows:
        m = monthly.setdefault(r["date"][:7], {
            "ym": r["date"][:7], "picks": 0,
            "confirmed": 0, "weak": 0, "refuted": 0, "cancelled": 0, "pending": 0,
            "open": 0, "closed": 0, "withdrawn": 0,
        })
        m["picks"] += 1
        m[v["status"]] += 1

    cutoff = date.fromordinal(day.toordinal() - LIST_DAYS).isoformat()
    picks_out = []
    for r, v in rows:
        if r["date"] < cutoff:
            continue
        picks_out.append({
            "id": r["id"], "date": r["date"], "kind": r["kind"], "kindLabel": r["kindLabel"],
            "title": r["title"], "sub": r["sub"], "lat": r["lat"], "lng": r["lng"],
            "coach": r.get("coach", False), "headline": r.get("headline", ""),
            "statusLabel": STATUS_LABEL[v["status"]], **v,
            **({"amount": r["amount"], "median": r["median"], "dealtAt": r["dealtAt"]}
               if r["kind"] in URGENT_KINDS else {"mgmtNo": r["mgmtNo"], "trail": [
                   [o[0], o[1], o[2]] for o in (r.get("obs") or [])
               ]}),
        })

    first = min((r["date"] for r in state["picks"].values()), default=None)
    return {
        "generatedAt": day.isoformat(),
        "since": first,
        "total": len(rows),
        "byKind": {k: sum(1 for r, _ in rows if r["kind"] == k) for k in (*URGENT_KINDS, "auction")},
        "coachN": sum(1 for r, _ in rows if r.get("coach")),
        "urgent": {
            **urgent_stats(urgent),
            "byKind": {k: urgent_stats([x for x in urgent if x[0]["kind"] == k]) for k in URGENT_KINDS},
        },
        "coach": urgent_stats([x for x in urgent if x[0].get("coach")]),
        "auction": {
            "n": len(auction), **a_cnt,
            "avgExtraFails": round(sum(extra) / len(extra), 2) if extra else None,
            "medianDaysToClose": median(days_to) if days_to else None,
            "avgPickRate": round(sum(pick_rates) / len(pick_rates), 1) if pick_rates else None,
            "avgLastRate": round(sum(last_rates) / len(last_rates), 1) if last_rates else None,
        },
        "monthly": sorted(monthly.values(), key=lambda m: m["ym"]),
        "picks": picks_out,
        "method": {
            "confirmRetention": int(CONFIRM_RETENTION * 100),
            "minFollow": MIN_FOLLOW,
            "urgentTrackDays": URGENT_TRACK_DAYS,
            "auctionTrackDays": AUCTION_TRACK_DAYS,
        },
    }


# ── 파이프라인 진입점 ──────────────────────────────────────

def update(day: date, screener_payload: dict, raws: dict[str, dict] | None,
           auction_items: list[dict] | None) -> dict | None:
    """매일 빌드에서 호출: 오늘 추천 등록 → 공매·급매 관찰 → performance.json."""
    out_dir = config.OUT_DIR
    summary = out_dir / "summary" / "apt.json"
    if not summary.exists():
        return None
    regions = region_index(json.loads(summary.read_text(encoding="utf-8"))["regions"])
    cache: dict[tuple[str, str], dict | None] = {}

    def load_trade(kind: str, code: str) -> dict | None:
        k = (kind, code)
        if k not in cache:
            p = out_dir / kind / f"{code}.json"
            cache[k] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
        return cache[k]

    state = load_state()
    by_no = auction_index(auction_items or [])
    register(
        state, screener_payload.get("dailyPicks") or [],
        (screener_payload.get("coach") or {}).get("pickKind"),
        day, regions, load_trade, by_no, raws,
    )
    # 공매 수집이 실패한 날(목록이 비었음)은 '전부 사라짐'으로 오판하지 않게 관찰을 건너뛴다.
    if by_no:
        observe_auction(state, by_no, day)
    observe_urgent(state, load_trade, day)
    save_state(state)
    perf = build_performance(state, day)
    text = json.dumps(perf, ensure_ascii=False, separators=(",", ":"))
    (out_dir / "performance.json").write_text(text, encoding="utf-8")
    u, a = perf["urgent"], perf["auction"]
    print(
        f"  추천 실적: 누적 {perf['total']}건 · 급매 판정 {u['judged']}/{u['n']} 할인확인 {u['confirmRate']}% · "
        f"공매 진행 {a['open']}/낙찰추정 {a['closed']}/취소추정 {a['withdrawn']} · {len(text)/1024:.1f} KB"
    )
    return perf
