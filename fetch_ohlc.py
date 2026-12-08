#!/usr/bin/env python3
"""
일봉(시가·고가·저가·종가·거래량) 수집 — 자산관리 대시보드의 캔들 차트·거래량·체결 위치용.

tickers.json의 US·KR 종목마다 ohlc/<티커>.json 파일을 만든다(지수 BENCH는 제외).
대시보드는 종목 차트나 매매일지를 열 때 그 종목 파일만 받아 쓴다.

- 매번 fx_start(기본 2021-01-01)부터 '전체'를 다시 받는다.
  → 액면분할이 나도 과거 가격까지 새로 조정돼 절벽이 생기지 않는다(history.json과 다른 점).
- 미국: yfinance auto_adjust=False → 분할만 조정, 배당은 조정 안 함 = 실제 체결가와 비교 가능.
  (BRKB처럼 클래스 주식은 야후 심볼 BRK-B로 조회, 파일 이름은 원래 티커)
- 한국: pykrx get_market_ohlcv (수정주가).
- 한 종목이 실패해도 그 종목의 기존 파일은 그대로 두고 나머지는 계속한다.

파일 형식(열 방향으로 저장해 크기를 줄임):
  {"t":"NVDA","mkt":"US","asof":"2026-12-07 17:20","d":[날짜...],"o":[...],"h":[...],"l":[...],"c":[...],"v":[...]}
"""
import json
import math
import os
import sys
import datetime as dt
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
OUT_DIR = "ohlc"
YH = {"BRKB": "BRK-B", "BRKA": "BRK-A", "BFB": "BF-B"}


def load_tickers(path="tickers.json"):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    us = [str(t).strip().upper() for t in cfg.get("US", []) if str(t).strip()]
    kr = []
    for t in cfg.get("KR", []):
        d = "".join(ch for ch in str(t).strip() if ch.isdigit())
        if d:
            kr.append(d.zfill(6))
    return us, kr, cfg.get("fx_start", "2021-01-01")


def _ok(v):
    return v is not None and not (isinstance(v, float) and math.isnan(v))


def _px(v):
    v = float(v)
    return round(v, 4) if v < 1 else round(v, 2)


def fetch_us(ticker, start, end):
    import yfinance as yf
    h = yf.Ticker(YH.get(ticker, ticker)).history(
        start=start, end=end, interval="1d", auto_adjust=False, actions=False)
    rows = []
    if h is None or h.empty:
        return rows
    for idx, r in h.iterrows():
        o, hi, lo, c, v = r.get("Open"), r.get("High"), r.get("Low"), r.get("Close"), r.get("Volume")
        if not (_ok(c) and c > 0 and _ok(hi) and _ok(lo)):
            continue
        o = o if (_ok(o) and o > 0) else c
        rows.append((idx.date().isoformat(), _px(o), _px(hi), _px(lo), _px(c), int(v) if _ok(v) else 0))
    return rows


def fetch_kr(ticker, start, end):
    from pykrx import stock as krx
    df = krx.get_market_ohlcv(start.replace("-", ""), end.replace("-", ""), ticker)
    rows = []
    if df is None or df.empty:
        return rows
    for idx, r in df.iterrows():
        c = r.get("종가")
        if not c or c <= 0:
            continue
        o, hi, lo = r.get("시가"), r.get("고가"), r.get("저가")
        if not o or o <= 0:          # 거래정지일 등: 시가·고가·저가가 0으로 옴
            o = hi = lo = c
        d = idx.date().isoformat() if hasattr(idx, "date") else str(idx)[:10]
        rows.append((d, int(o), int(hi), int(lo), int(c), int(r.get("거래량") or 0)))
    return rows


def write(ticker, mkt, rows, asof):
    rows.sort(key=lambda x: x[0])
    obj = {"t": ticker, "mkt": mkt, "asof": asof,
           "d": [r[0] for r in rows], "o": [r[1] for r in rows], "h": [r[2] for r in rows],
           "l": [r[3] for r in rows], "c": [r[4] for r in rows], "v": [r[5] for r in rows]}
    path = os.path.join(OUT_DIR, ticker + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def main():
    now = dt.datetime.now(KST)
    asof = now.strftime("%Y-%m-%d %H:%M")
    end_us = (now.date() + dt.timedelta(days=1)).isoformat()   # yfinance end는 그날 제외
    end_kr = now.date().isoformat()
    us, kr, start = load_tickers()
    os.makedirs(OUT_DIR, exist_ok=True)
    print(f"일봉 수집 {asof} KST · US {len(us)} · KR {len(kr)} · {start}~")
    failures = []
    for mkt, lst, fn, end in (("US", us, fetch_us, end_us), ("KR", kr, fetch_kr, end_kr)):
        for tk in lst:
            try:
                rows = fn(tk, start, end)
            except Exception as e:  # 한 종목 실패가 전체를 멈추지 않게
                failures.append(f"{mkt}:{tk}")
                print(f"  [{mkt}] {tk} 실패: {e}", file=sys.stderr)
                continue
            if len(rows) < 2:
                failures.append(f"{mkt}:{tk}(빈값)")
                print(f"  [{mkt}] {tk}: 데이터 없음 — 기존 파일 유지", file=sys.stderr)
                continue
            write(tk, mkt, rows, asof)
            print(f"  [{mkt}] {tk}: {len(rows)}일 ({rows[0][0]} ~ {rows[-1][0]})")
    if failures:
        print("실패:", ", ".join(failures))
    total = len(us) + len(kr)
    if total and len(failures) == total:
        sys.exit(1)   # 전부 실패하면 워크플로를 실패로 표시해 알아챌 수 있게


if __name__ == "__main__":
    main()
