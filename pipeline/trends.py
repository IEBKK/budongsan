"""부동산 동향 분석 · 지역별 상승 신호 — trend.json

수집 창은 최근 3개월뿐이라, 매일 계산한 월별 지표를 pipeline/cache/trend_history.json 에
누적한다(커밋 대상). 지난 달 값은 늦게 신고된 거래가 들어오는 동안 매일 덮어써 완성되고,
창 밖으로 밀려나면 그대로 고정된다.

가격 변동 — 아파트 '동일 단지·동일 면적' 비교
  · 같은 단지·같은 전용면적(㎡ 반올림)이 두 달 모두 거래된 칸만 골라 ㎡당 가격 중위값의
    로그 변화율을 구하고, 시군구 값은 그 칸들의 중위값으로 한다.
  · 단순 평균 시세는 '그 달 어떤 단지가 거래됐나'에 따라 크게 출렁이므로 쓰지 않는다.
  · 시도·전국 값은 시군구 값을 비교 칸 수로 가중한 중위값.
  · 상가·토지는 같은 물건의 반복 거래가 드물어 거래량과 ㎡당 단가 중위값만 보여 준다.

상승 신호 점수(0~100) — 다음 달 상대적으로 더 오를 가능성
  · 자체 모멘텀: 최근 두 달 동일 단지 변동 합
  · 주변 모멘텀: 반경 25km 이웃 시군구 자체 모멘텀의 중위값
  · 두 값의 백분위 순위 평균. 가중치는 맞추지 않고 동일 가중(과적합 방지).
  · 근거: 2026-07~12 히스토리 검증에서 자체+주변 모멘텀의 다음 달 순위 상관이 0.26~0.35
    (12월 잠정치 대상은 0.09). 거래량 증가·'저평가 따라잡기'는 오히려 반대로 움직여 넣지 않았다.
  · 월마다 그달 점수를 기록해 두고, 다음 달 결과가 나오면 상위 20%·하위 20% 의
    실제 상승 비율로 채점한다(예측 검증 기록).
"""
from __future__ import annotations

import json
import math
from datetime import date, timedelta
from statistics import median
from typing import Callable, Iterable

from . import config

HISTORY_PATH = config.CACHE_DIR / "trend_history.json"
KINDS = ("apt", "commercial", "land")
MIN_CELLS = 3          # 이 수 미만이면 그 달 변동을 계산하지 않는다
MIN_SIGNAL_CELLS = 10  # 점수·채점 대상이 되려면 신호 월(또는 결과 월)에 이만큼 비교 칸이 필요
NEIGHBOR_KM = 25.0
TIER_SHARE = 0.2       # 상위·하위 20%

DocLoader = Callable[[str, str], "dict | None"]  # (kind, code) → 지역 파일


# ── 월 계산 ────────────────────────────────────────────────

def _ym_add(ym: str, n: int) -> str:
    y, m = int(ym[:4]), int(ym[4:]) + n
    while m > 12:
        y, m = y + 1, m - 12
    while m < 1:
        y, m = y - 1, m + 12
    return f"{y}{m:02d}"


def _ym(d: date) -> str:
    return f"{d.year}{d.month:02d}"


def signal_month(today: date) -> str:
    """점수를 매기는 기준 달 — 지난 달(이번 달은 신고가 덜 들어와 신호로 쓰지 않는다)."""
    return _ym_add(_ym(today), -1)


def provisional_from(today: date) -> str:
    """이 달 이후는 신고 기한(계약 후 30일)이 안 지나 잠정치다."""
    return _ym(today - timedelta(days=30))


# ── 지역 파일 → 월별 지표 ──────────────────────────────────

def _wmedian(values: list[float], weights: list[float]) -> float | None:
    if not values:
        return None
    pairs = sorted(zip(values, weights))
    total = sum(w for _, w in pairs)
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= total / 2:
            return v
    return pairs[-1][0]


def region_window(doc_by_kind: dict[str, dict | None], months: list[str]) -> dict:
    """한 시군구의 수집 창 지표.

    반환: {kind: {ym: {count, ppm2}}, 'pairs': {ym: {chg(로그), n}}}
    pairs[ym] 은 (ym-1 → ym) 동일 단지·면적 비교.
    """
    out: dict = {}
    for kind in KINDS:
        doc = doc_by_kind.get(kind) or {}
        per: dict[str, list[float]] = {ym: [] for ym in months}
        for it in doc.get("items", []):
            for dl in it.get("deals", []):
                area = dl.get("area") or 0
                if dl.get("ym") in per and area > 0 and dl.get("amount"):
                    per[dl["ym"]].append(dl["amount"] / area)
        out[kind] = {
            ym: {"count": len(v), "ppm2": round(median(v), 1) if v else None} for ym, v in per.items()
        }
    # 아파트 동일 단지·면적 비교
    cells: dict[tuple, dict[str, list[float]]] = {}
    for it in (doc_by_kind.get("apt") or {}).get("items", []):
        for dl in it.get("deals", []):
            area = dl.get("area") or 0
            if area <= 0 or not dl.get("amount"):
                continue
            cells.setdefault((it.get("id"), round(area)), {}).setdefault(dl["ym"], []).append(
                dl["amount"] / area
            )
    pairs = {}
    for prev, cur in zip(months, months[1:]):
        if _ym_add(prev, 1) != cur:
            continue
        rs = [
            math.log(median(by[cur]) / median(by[prev]))
            for by in cells.values()
            if by.get(prev) and by.get(cur)
        ]
        pairs[cur] = {"chg": round(median(rs), 5) if len(rs) >= MIN_CELLS else None, "n": len(rs)}
    out["pairs"] = pairs
    return out


# ── 히스토리 ───────────────────────────────────────────────

def load_history() -> dict:
    if HISTORY_PATH.exists():
        try:
            h = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
            if isinstance(h.get("regions"), dict):
                return h
        except json.JSONDecodeError:
            pass
    return {"version": 1, "regions": {}, "predictions": {}}


def save_history(h: dict) -> None:
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.write_text(
        json.dumps(h, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8"
    )


def merge_window(h: dict, code: str, win: dict) -> None:
    """창 안의 달은 최신 값으로 덮어쓴다(늦은 신고 반영). 창 밖의 달은 건드리지 않는다."""
    reg = h["regions"].setdefault(code, {})
    for kind in KINDS:
        dst = reg.setdefault(kind, {})
        for ym, v in win.get(kind, {}).items():
            dst[ym] = v
    dst = reg.setdefault("pairs", {})
    for ym, v in win.get("pairs", {}).items():
        dst[ym] = v


# ── 점수 ───────────────────────────────────────────────────

def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot((a[0] - b[0]) * 111.0, (a[1] - b[1]) * 88.0)


def neighbors(regions: list[dict]) -> dict[str, list[str]]:
    pos = {r["code"]: (r["lat"], r["lng"]) for r in regions if r.get("lat") and r.get("lng")}
    return {
        c: [d for d in pos if d != c and _km(pos[c], pos[d]) < NEIGHBOR_KM] for c in pos
    }


def _pct_rank(values: dict[str, float]) -> dict[str, float]:
    """0~1 백분위 순위(동률은 평균 순위)."""
    items = sorted(values.items(), key=lambda kv: kv[1])
    n = len(items)
    out: dict[str, float] = {}
    i = 0
    while i < n:
        j = i
        while j + 1 < n and items[j + 1][1] == items[i][1]:
            j += 1
        r = ((i + j) / 2) / (n - 1) if n > 1 else 0.5
        for k in range(i, j + 1):
            out[items[k][0]] = r
        i = j + 1
    return out


def score_regions(h: dict, sig: str, nbrs: dict[str, list[str]]) -> dict[str, dict]:
    """기준 달 sig 의 상승 신호 점수. {code: {score, own, nbr}} — own/nbr 는 로그 변화율 합."""
    prev = _ym_add(sig, -1)
    own: dict[str, float] = {}
    for code, reg in h["regions"].items():
        p = reg.get("pairs", {})
        cur = p.get(sig) or {}
        if cur.get("chg") is None or cur.get("n", 0) < MIN_SIGNAL_CELLS:
            continue
        own[code] = cur["chg"] + ((p.get(prev) or {}).get("chg") or 0.0)
    if len(own) < 10:
        return {}
    nbr = {}
    for code, v in own.items():
        vs = [own[d] for d in nbrs.get(code, []) if d in own]
        nbr[code] = median(vs) if vs else v
    ro, rn = _pct_rank(own), _pct_rank(nbr)
    return {
        c: {"score": round(50 * (ro[c] + rn[c]), 1), "own": round(own[c], 5), "nbr": round(nbr[c], 5)}
        for c in own
    }


def grade(h: dict, sig: str, scores: dict[str, float]) -> dict | None:
    """기준 달 sig 점수로 다음 달 결과를 채점."""
    tgt = _ym_add(sig, 1)
    tested = []
    for code, sc in scores.items():
        p = (h["regions"].get(code) or {}).get("pairs", {}).get(tgt) or {}
        if p.get("chg") is not None and p.get("n", 0) >= MIN_SIGNAL_CELLS:
            tested.append((sc, p["chg"], code))
    if len(tested) < 20:
        return None
    tested.sort(key=lambda t: -t[0])
    q = max(1, int(len(tested) * TIER_SHARE))
    top, bot = tested[:q], tested[-q:]

    def up(rows):
        return round(100 * sum(1 for r in rows if r[1] > 0) / len(rows), 1)

    def med(rows):
        return round(100 * (math.exp(median(r[1] for r in rows)) - 1), 2)

    # 순위 상관(스피어만)
    xs = _pct_rank({r[2]: r[0] for r in tested})
    ys = _pct_rank({r[2]: r[1] for r in tested})
    n = len(tested)
    mx = sum(xs.values()) / n
    my = sum(ys.values()) / n
    num = sum((xs[c] - mx) * (ys[c] - my) for c in xs)
    den = math.sqrt(sum((v - mx) ** 2 for v in xs.values()) * sum((v - my) ** 2 for v in ys.values()))
    return {
        "n": n,
        "topN": q,
        "topUp": up(top),
        "botUp": up(bot),
        "allUp": up(tested),
        "topMedian": med(top),
        "botMedian": med(bot),
        "allMedian": med(tested),
        "ic": round(num / den, 3) if den else None,
    }


# ── 웹 산출물 ──────────────────────────────────────────────

def _pct(log_chg: float | None, digits: int = 2) -> float | None:
    return None if log_chg is None else round(100 * (math.exp(log_chg) - 1), digits)


def _agg_chg(h: dict, codes: Iterable[str], ym: str) -> tuple[float | None, int, float | None]:
    """(가중 중위 로그 변동, 비교 칸 합, 상승 지역 비율%)"""
    vals, ws = [], []
    for c in codes:
        p = (h["regions"].get(c) or {}).get("pairs", {}).get(ym) or {}
        if p.get("chg") is not None:
            vals.append(p["chg"])
            ws.append(p["n"])
    if not vals:
        return None, 0, None
    up = round(100 * sum(1 for v in vals if v > 0) / len(vals), 1)
    return _wmedian(vals, ws), int(sum(ws)), up


def tier_of(rank_pct: float) -> str:
    if rank_pct >= 1 - TIER_SHARE:
        return "strong"
    if rank_pct >= 1 - 2 * TIER_SHARE:
        return "up"
    if rank_pct < TIER_SHARE:
        return "down"
    if rank_pct < 2 * TIER_SHARE:
        return "weak"
    return "neutral"


def build_payload(h: dict, today: date, regions: list[dict]) -> dict:
    sig = signal_month(today)
    prov = provisional_from(today)
    nbrs = neighbors(regions)
    info = {r["code"]: r for r in regions}
    codes = [r["code"] for r in regions]

    all_months = sorted(
        {ym for reg in h["regions"].values() for ym in reg.get("apt", {})}
    )
    all_months = [m for m in all_months if m <= _ym(today)]

    # 전국 월별
    nation = []
    index = 100.0
    for i, ym in enumerate(all_months):
        row: dict = {"ym": ym, "provisional": ym >= prov}
        if i > 0:
            chg, n, up = _agg_chg(h, codes, ym)
            if chg is not None:
                index *= math.exp(chg)
            row.update({"chg": _pct(chg), "cells": n, "upShare": up})
        row["index"] = round(index, 2)
        for kind in KINDS:
            row[kind] = {
                "count": sum(
                    (((h["regions"].get(c) or {}).get(kind) or {}).get(ym) or {}).get("count", 0)
                    for c in codes
                )
            }
        nation.append(row)

    # 점수 — 이번 기준 달은 기록해 두고(다음 달 채점용), 지난 기록은 채점한다
    scored = score_regions(h, sig, nbrs)
    if scored:
        h.setdefault("predictions", {})[sig] = {
            "scores": {c: v["score"] for c, v in scored.items()},
            "updatedAt": today.isoformat(),
        }
    ranks = _pct_rank({c: v["score"] for c, v in scored.items()}) if scored else {}

    # 비교 기간: 기준 달까지 확정에 가까운 최근 3개 변동
    recent = [m for m in all_months[1:] if m <= sig][-3:]
    last = recent[-1] if recent else None

    out_regions = []
    for code in codes:
        reg = h["regions"].get(code) or {}
        p = reg.get("pairs", {})
        r = info[code]
        chg3 = [p[m]["chg"] for m in recent if (p.get(m) or {}).get("chg") is not None]
        apt = reg.get("apt", {})
        cnt_recent = [apt.get(m, {}).get("count", 0) for m in recent]
        vol = None
        if len(cnt_recent) >= 2 and sum(cnt_recent[:-1]) > 0:
            base = sum(cnt_recent[:-1]) / (len(cnt_recent) - 1)
            vol = round(100 * (cnt_recent[-1] / base - 1), 1) if base else None
        s = scored.get(code)
        out_regions.append({
            "code": code,
            "sido": r.get("sido", ""),
            "name": r.get("name", ""),
            "lat": r.get("lat"),
            "lng": r.get("lng"),
            "monthly": [
                {
                    "ym": m,
                    "chg": _pct((p.get(m) or {}).get("chg")),
                    "cells": (p.get(m) or {}).get("n", 0),
                    "count": apt.get(m, {}).get("count", 0),
                }
                for m in all_months
            ],
            "chg3": _pct(sum(chg3)) if len(chg3) == len(recent) and recent else None,
            "lastChg": _pct((p.get(last) or {}).get("chg")) if last else None,
            "lastCells": (p.get(last) or {}).get("n", 0) if last else 0,
            "volChg": vol,
            "score": s["score"] if s else None,
            "rank": None,
            "tier": tier_of(ranks[code]) if s else None,
            "own": _pct(s["own"]) if s else None,
            "nbr": _pct(s["nbr"]) if s else None,
            "nbrCount": len([d for d in nbrs.get(code, []) if d in scored]) if s else 0,
        })
    ranked = sorted([x for x in out_regions if x["score"] is not None], key=lambda x: -x["score"])
    for i, x in enumerate(ranked, 1):
        x["rank"] = i

    # 시도
    sidos: dict[str, list[str]] = {}
    for r in regions:
        sidos.setdefault(r.get("sido", ""), []).append(r["code"])
    sido_rows = []
    for sido, cs in sidos.items():
        chg3_parts = [_agg_chg(h, cs, m)[0] for m in recent]
        last_chg, last_n, up = _agg_chg(h, cs, last) if last else (None, 0, None)
        sc = [scored[c]["score"] for c in cs if c in scored]
        cnt = [sum(((h["regions"].get(c) or {}).get("apt") or {}).get(m, {}).get("count", 0) for c in cs) for m in recent]
        vol = None
        if len(cnt) >= 2 and sum(cnt[:-1]) > 0:
            vol = round(100 * (cnt[-1] / (sum(cnt[:-1]) / (len(cnt) - 1)) - 1), 1)
        sido_rows.append({
            "sido": sido,
            "regions": len(cs),
            "chg3": _pct(sum(chg3_parts)) if chg3_parts and all(v is not None for v in chg3_parts) else None,
            "lastChg": _pct(last_chg),
            "cells": last_n,
            "upShare": up,
            "volChg": vol,
            "avgScore": round(sum(sc) / len(sc), 1) if sc else None,
            "strong": sum(1 for c in cs if c in scored and tier_of(ranks[c]) == "strong"),
            "count": cnt[-1] if cnt else 0,
        })
    sido_rows.sort(key=lambda s: -(s["chg3"] if s["chg3"] is not None else -999))

    # 예측 검증 기록
    track = []
    for s_ym in sorted(h.get("predictions", {})):
        pred = h["predictions"][s_ym]
        tgt = _ym_add(s_ym, 1)
        g = grade(h, s_ym, pred["scores"])
        top = sorted(pred["scores"].items(), key=lambda kv: -kv[1])[:5]
        track.append({
            "signalYm": s_ym,
            "targetYm": tgt,
            "provisional": tgt >= prov,
            "pending": g is None,
            "regions": len(pred["scores"]),
            "top": [info[c]["name"] if c in info else c for c, _ in top],
            **(g or {}),
        })
    graded = [t for t in track if not t["pending"]]
    final = [t for t in graded if not t["provisional"]]
    pool = final or graded

    def avg(key):
        vs = [t[key] for t in pool if t.get(key) is not None]
        return round(sum(vs) / len(vs), 1) if vs else None

    return {
        "generatedAt": today.isoformat(),
        "signalMonth": sig,
        "targetMonth": _ym_add(sig, 1),
        "provisionalFrom": prov,
        "months": all_months,
        "recent": recent,
        "nation": nation,
        "sido": sido_rows,
        "regions": out_regions,
        "track": track,
        "backtest": {
            "tests": len(pool),
            "finalOnly": bool(final),
            "topUp": avg("topUp"),
            "botUp": avg("botUp"),
            "allUp": avg("allUp"),
            "topMedian": avg("topMedian"),
            "botMedian": avg("botMedian"),
            "ic": round(sum(t["ic"] for t in pool if t.get("ic") is not None) / len(pool), 3) if pool else None,
        },
        "method": {
            "price": "아파트 동일 단지·동일 전용면적이 두 달 모두 거래된 칸의 ㎡당 가격 중위값 변화율 → 시군구 중위값",
            "aggregate": "시도·전국은 시군구 변동을 비교 칸 수로 가중한 중위값",
            "score": "최근 2개월 자체 변동 + 반경 25km 이웃 지역 변동의 백분위 순위 평균 (0~100)",
            "minCells": MIN_SIGNAL_CELLS,
            "neighborKm": NEIGHBOR_KM,
        },
    }


def update(today: date, regions: list[dict], load_doc: DocLoader, months: list[str]) -> dict | None:
    """매일 빌드에서 호출 — 히스토리 갱신 + trend.json 기록."""
    h = load_history()
    for r in regions:
        docs = {k: load_doc(k, r["code"]) for k in KINDS}
        merge_window(h, r["code"], region_window(docs, months))
    payload = build_payload(h, today, regions)
    save_history(h)
    out = config.OUT_DIR / "trend.json"
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    out.write_text(text, encoding="utf-8")
    bt = payload["backtest"]
    nat = [n for n in payload["nation"] if n.get("chg") is not None]
    last = nat[-1] if nat else {}
    print(
        f"  동향 분석: 월 {len(payload['months'])}개 · 최근 {last.get('ym')} 전국 {last.get('chg')}% · "
        f"신호 {payload['signalMonth']} 점수 {sum(1 for r in payload['regions'] if r['score'] is not None)}곳 · "
        f"검증 {bt['tests']}회 상위20% 상승 {bt['topUp']}% (전체 {bt['allUp']}%) · {len(text.encode('utf-8'))/1024:.1f} KB"
    )
    return payload
