"""End-of-day and forward-horizon evaluator for immutable StockMind recommendations.

Input: recommendation_archive.json (append-only list of dated recommendation records).
Output: prediction_accuracy.json. Uses Yahoo Finance/yfinance public observations as
research data only; availability, timestamps and coverage are checked and reported.
No orders are placed and no price is represented as an executable fill.
"""
import json
import math
from pathlib import Path
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / "recommendation_archive.json"
OUTPUT = ROOT / "prediction_accuracy.json"
IST = ZoneInfo("Asia/Kolkata")


def num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def load_archive():
    if not ARCHIVE.exists():
        return []
    data = json.loads(ARCHIVE.read_text())
    if not isinstance(data, list):
        raise ValueError("recommendation_archive.json must contain a JSON list")
    return data


def evaluate_record(rec, yf, now):
    required = ("id", "symbol", "category", "recommendation_time", "entry", "target", "stop")
    if not all(rec.get(k) not in (None, "") for k in required):
        return {"id": rec.get("id"), "status": "INVALID_RECORD", "reason": "Missing required immutable fields"}
    category = str(rec["category"]).lower()
    if category not in ("intraday", "short", "long"):
        return {"id": rec["id"], "status": "INVALID_RECORD", "reason": "Unknown category"}
    try:
        issued = datetime.fromisoformat(str(rec["recommendation_time"]).replace("Z", "+00:00"))
        if issued.tzinfo is None:
            raise ValueError()
    except ValueError:
        return {"id": rec["id"], "status": "INVALID_RECORD", "reason": "Timestamp must include timezone"}
    entry, target, stop = num(rec["entry"]), num(rec["target"]), num(rec["stop"])
    if not all((entry, target, stop)) or not (stop < entry < target):
        return {"id": rec["id"], "status": "INVALID_RECORD", "reason": "Expected long setup with stop < entry < target"}

    # Short/long horizon is deliberately evaluated as ongoing until its declared expiry.
    horizon_end = rec.get("valid_until")
    if category != "intraday" and not horizon_end:
        return {"id": rec["id"], "status": "PENDING", "reason": "No valid_until date; cannot fairly score forward horizon"}
    end_date = date.fromisoformat(horizon_end) if horizon_end else issued.astimezone(IST).date()
    start_date = issued.astimezone(IST).date()
    if now.astimezone(IST).date() < end_date:
        final = {"id": rec["id"], "symbol": rec["symbol"], "category": category,
                 "issued": rec["recommendation_time"], "status": "PENDING",
                 "reason": "Evaluation horizon has not ended"}
    else:
        ticker = str(rec["symbol"]).strip().upper()
        if not ticker.endswith(".NS"):
            ticker += ".NS"
        try:
            period_end = end_date + timedelta(days=1)
            interval = "5m" if category == "intraday" else "1d"
            hist = yf.Ticker(ticker).history(start=start_date.isoformat(),
                end=period_end.isoformat(), interval=interval, auto_adjust=False)
        except Exception as exc:
            return {"id": rec["id"], "symbol": rec["symbol"], "category": category,
                    "status": "DATA_UNAVAILABLE", "reason": str(exc)}
        if hist is None or hist.empty:
            return {"id": rec["id"], "symbol": rec["symbol"], "category": category,
                    "status": "DATA_UNAVAILABLE", "reason": "No price candles returned"}
        # Do not score candles before the recommendation timestamp.
        try:
            idx = hist.index
            if idx.tz is None:
                hist.index = idx.tz_localize("UTC")
            hist = hist[hist.index >= issued.astimezone(ZoneInfo("UTC"))]
        except Exception:
            pass
        if hist.empty:
            return {"id": rec["id"], "symbol": rec["symbol"], "category": category,
                    "status": "DATA_UNAVAILABLE", "reason": "No candles after recommendation timestamp"}
        highs = [num(x) for x in hist["High"].tolist()]
        lows = [num(x) for x in hist["Low"].tolist()]
        highs = [x for x in highs if x is not None]
        lows = [x for x in lows if x is not None]
        hit_target = any(x >= target for x in highs)
        hit_stop = any(x <= stop for x in lows)
        if hit_target and hit_stop:
            status = "AMBIGUOUS_BOTH_LEVELS_TOUCHED"
            reason = "Both target and stop appeared in the evaluation candles; sequence is not safely inferred"
        elif hit_target:
            status, reason = "TARGET_REACHED", "Target observed in historical candle data"
        elif hit_stop:
            status, reason = "STOP_LOSS_HIT", "Stop observed in historical candle data"
        else:
            status, reason = "NEITHER_REACHED", "Neither target nor stop observed by horizon end"
        final = {"id": rec["id"], "symbol": rec["symbol"], "category": category,
                 "issued": rec["recommendation_time"], "entry": entry, "target": target,
                 "stop": stop, "status": status, "reason": reason,
                 "observed_from": str(hist.index[0]), "observed_to": str(hist.index[-1]),
                 "data_source": "Yahoo Finance via yfinance; historical observations, not fills"}
    return final


def main():
    try:
        import yfinance as yf
    except ImportError:
        raise SystemExit("Missing dependency: install yfinance before running evaluator")
    now = datetime.now(IST)
    records = load_archive()
    results = [evaluate_record(r, yf, now) for r in records]
    summary = {}
    for cat in ("intraday", "short", "long"):
        rows = [r for r in results if r.get("category") == cat]
        scored = [r for r in rows if r.get("status") in ("TARGET_REACHED", "STOP_LOSS_HIT", "NEITHER_REACHED")]
        wins = sum(r["status"] == "TARGET_REACHED" for r in scored)
        summary[cat] = {"total": len(rows), "evaluated": len(scored), "pending": sum(r.get("status") == "PENDING" for r in rows),
                        "data_unavailable": sum(r.get("status") == "DATA_UNAVAILABLE" for r in rows),
                        "ambiguous": sum(r.get("status") == "AMBIGUOUS_BOTH_LEVELS_TOUCHED" for r in rows),
                        "target_rate": round(100*wins/len(scored), 2) if scored else None}
    OUTPUT.write_text(json.dumps({"generated_at": now.isoformat(),
        "method": "Historical candle evaluation; not executable fills or a guarantee of future performance",
        "summary": summary, "results": results}, indent=2) + "\n")
    print("Saved", OUTPUT.name, "with", len(results), "recommendations")


if __name__ == "__main__":
    main()
