"""Evaluate archived StockMind BUY recommendations against historical candles.

Public historical prices are observations, never executable fills. Only explicitly
archived BUY recommendations are eligible; research shortlists and BUY WATCHLIST
signals must not be converted into trades.
"""
import json
import math
from pathlib import Path
from datetime import datetime, date, timedelta, time
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT / "recommendation_archive.json"
OUTPUT = ROOT / "prediction_accuracy.json"
IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")
CATEGORIES = ("intraday", "short", "long")
INTRADAY_CUTOFF = time(15, 45)


def num(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def load_archive():
    data = json.loads(ARCHIVE.read_text(encoding="utf-8")) if ARCHIVE.exists() else []
    if not isinstance(data, list):
        raise ValueError("recommendation_archive.json must contain a JSON list")
    return data


def pending(rec, reason):
    return {"id": rec.get("id"), "symbol": rec.get("symbol"),
            "category": rec.get("category"), "status": "PENDING", "reason": reason}


def evaluate_record(rec, yf, now):
    if not isinstance(rec, dict):
        return {"status": "INVALID_RECORD", "reason": "Record must be an object"}
    required = ("id", "symbol", "category", "recommendation_time", "entry", "target", "stop")
    if any(rec.get(k) in (None, "") for k in required):
        return {"id": rec.get("id"), "status": "INVALID_RECORD",
                "reason": "Missing immutable recommendation fields"}
    category = str(rec["category"]).lower()
    if category not in CATEGORIES:
        return {"id": rec["id"], "status": "INVALID_RECORD", "reason": "Unknown category"}
    try:
        issued = datetime.fromisoformat(str(rec["recommendation_time"]).replace("Z", "+00:00"))
        if issued.tzinfo is None:
            raise ValueError("timezone required")
    except ValueError:
        return {"id": rec["id"], "status": "INVALID_RECORD",
                "reason": "recommendation_time must include a timezone"}
    entry, target, stop = num(rec["entry"]), num(rec["target"]), num(rec["stop"])
    if any(v is None or v <= 0 for v in (entry, target, stop)) or not stop < entry < target:
        return {"id": rec["id"], "status": "INVALID_RECORD",
                "reason": "Expected positive long setup with stop < entry < target"}

    issued_ist = issued.astimezone(IST)
    if category == "intraday":
        end_day = issued_ist.date()
        if now.astimezone(IST).date() == end_day and now.astimezone(IST).time() < INTRADAY_CUTOFF:
            return pending(rec, "Intraday session has not reached the 15:45 IST evaluation cutoff")
        if now.astimezone(IST).date() < end_day:
            return pending(rec, "Recommendation date is in the future")
        interval = "5m"
        if (now.astimezone(IST).date() - end_day).days > 59:
            return {"id": rec["id"], "symbol": rec["symbol"], "category": category,
                    "status": "DATA_UNAVAILABLE", "reason": "Yahoo 5-minute history retention does not cover this date"}
    else:
        raw_end = rec.get("valid_until")
        if not raw_end:
            return pending(rec, "Short/long recommendation needs a declared valid_until date")
        try:
            end_day = date.fromisoformat(str(raw_end))
        except ValueError:
            return {"id": rec["id"], "status": "INVALID_RECORD", "reason": "valid_until must be YYYY-MM-DD"}
        if end_day < issued_ist.date():
            return {"id": rec["id"], "status": "INVALID_RECORD", "reason": "valid_until precedes recommendation"}
        if now.astimezone(IST).date() < end_day:
            return pending(rec, "Forward evaluation horizon has not ended")
        if now.astimezone(IST).date() == end_day and now.astimezone(IST).time() < INTRADAY_CUTOFF:
            return pending(rec, "Final trading session has not reached the 15:45 IST cutoff")
        interval = "1d"

    ticker = str(rec["symbol"]).strip().upper()
    if not ticker.endswith(".NS"):
        ticker += ".NS"
    try:
        hist = yf.Ticker(ticker).history(
            start=issued_ist.date().isoformat(),
            end=(end_day + timedelta(days=1)).isoformat(),
            interval=interval,
            auto_adjust=False,
        )
    except Exception as exc:
        return {"id": rec["id"], "symbol": rec["symbol"], "category": category,
                "status": "DATA_UNAVAILABLE", "reason": str(exc)}
    if hist is None or hist.empty:
        return {"id": rec["id"], "symbol": rec["symbol"], "category": category,
                "status": "DATA_UNAVAILABLE", "reason": "No historical candles returned"}

    try:
        if hist.index.tz is None:
            hist.index = hist.index.tz_localize(UTC)
        hist = hist[hist.index >= issued.astimezone(UTC)]
        hist = hist[[stamp.date() <= end_day for stamp in hist.index]]
    except Exception as exc:
        return {"id": rec["id"], "symbol": rec["symbol"], "category": category,
                "status": "DATA_UNAVAILABLE", "reason": "Could not validate candle timestamps: " + str(exc)}
    if hist.empty:
        return {"id": rec["id"], "symbol": rec["symbol"], "category": category,
                "status": "DATA_UNAVAILABLE", "reason": "No candles inside recommendation window"}

    activated = False
    outcome = None
    outcome_reason = ""
    for _, candle in hist.iterrows():
        high, low = num(candle.get("High")), num(candle.get("Low"))
        if high is None or low is None:
            continue
        if not activated:
            if high < entry:
                continue
            activated = True
            if low <= stop:
                if high >= target:
                    outcome = "AMBIGUOUS_BOTH_LEVELS_SAME_CANDLE"
                    outcome_reason = "Target and stop were both inside the entry candle"
                else:
                    outcome = "AMBIGUOUS_ENTRY_AND_STOP_SAME_CANDLE"
                    outcome_reason = "Entry and stop were both inside the same candle; order cannot be inferred"
                break
        hit_target, hit_stop = high >= target, low <= stop
        if hit_target and hit_stop:
            outcome = "AMBIGUOUS_BOTH_LEVELS_SAME_CANDLE"
            outcome_reason = "Target and stop were both inside the same candle"
            break
        if hit_target:
            outcome, outcome_reason = "TARGET_REACHED", "Target observed after entry activation"
            break
        if hit_stop:
            outcome, outcome_reason = "STOP_LOSS_HIT", "Stop observed after entry activation"
            break

    if not activated:
        outcome, outcome_reason = "ENTRY_NOT_REACHED", "Price never reached the planned entry during the validity window"
    elif outcome is None:
        outcome, outcome_reason = "NEITHER_REACHED", "Entry activated; neither target nor stop observed by horizon end"

    return {
        "id": rec["id"], "symbol": ticker.replace(".NS", ""), "category": category,
        "issued": rec["recommendation_time"], "valid_until": end_day.isoformat(),
        "entry": entry, "target": target, "stop": stop, "status": outcome,
        "reason": outcome_reason, "observed_from": str(hist.index[0]),
        "observed_to": str(hist.index[-1]),
        "data_source": "Yahoo Finance via yfinance; historical observations, not fills",
    }


def main():
    try:
        import yfinance as yf
    except ImportError:
        raise SystemExit("Missing dependency: install yfinance")
    now = datetime.now(IST)
    records = load_archive()
    results = [evaluate_record(r, yf, now) for r in records]
    summary = {}
    for category in CATEGORIES:
        rows = [r for r in results if str(r.get("category", "")).lower() == category]
        counts = {status: sum(r.get("status") == status for r in rows) for status in (
            "TARGET_REACHED", "STOP_LOSS_HIT", "NEITHER_REACHED", "ENTRY_NOT_REACHED",
            "PENDING", "DATA_UNAVAILABLE", "AMBIGUOUS_BOTH_LEVELS_SAME_CANDLE",
            "AMBIGUOUS_ENTRY_AND_STOP_SAME_CANDLE", "INVALID_RECORD")}
        decisive = counts["TARGET_REACHED"] + counts["STOP_LOSS_HIT"]
        summary[category] = {
            "total": len(rows), "target_hits": counts["TARGET_REACHED"],
            "stop_hits": counts["STOP_LOSS_HIT"], "neither_reached": counts["NEITHER_REACHED"],
            "entry_not_reached": counts["ENTRY_NOT_REACHED"], "pending": counts["PENDING"],
            "data_unavailable": counts["DATA_UNAVAILABLE"],
            "ambiguous": counts["AMBIGUOUS_BOTH_LEVELS_SAME_CANDLE"] + counts["AMBIGUOUS_ENTRY_AND_STOP_SAME_CANDLE"],
            "invalid": counts["INVALID_RECORD"],
            "target_vs_stop_rate": round(100 * counts["TARGET_REACHED"] / decisive, 2) if decisive else None,
        }
    OUTPUT.write_text(json.dumps({
        "generated_at": now.isoformat(), "recommendations_archived": len(records),
        "summary": summary, "results": results,
        "method": "Historical candle validation; target_vs_stop_rate excludes pending, unavailable, ambiguous, neither-reached and entry-not-reached records. Not executable fills.",
    }, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print("Saved", OUTPUT.name, "with", len(results), "archived recommendations")


if __name__ == "__main__":
    main()
