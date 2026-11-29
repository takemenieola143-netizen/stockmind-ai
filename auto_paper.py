"""Prospective paper simulator. Only fresh, verified, explicitly eligible signals can open or signal-close positions."""
import json, math, pathlib
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ROOT=pathlib.Path(__file__).resolve().parent
CATEGORIES=("intraday","short","long")
WINDOW_START="2026-11-27"
WINDOW_END="2026-12-26"
MAX_AGE_SECONDS=900

def stamp(value):
    if not isinstance(value,str):
        raise ValueError("timestamp must be a string")
    d=datetime.fromisoformat(value.replace("Z","+00:00"))
    if d.tzinfo is None:
        raise ValueError("timezone required")
    return d

def positive(value):
    return type(value) in (int,float) and math.isfinite(value) and value>0

def fresh_signal(event,event_time):
    """Require an explicit eligible signal no more than 15 minutes before its quote."""
    if event.get("eligible") is not True or not isinstance(event.get("signal_time"),str):
        return False
    try:
        age=(event_time-stamp(event["signal_time"])).total_seconds()
    except (ValueError,TypeError,AttributeError):
        return False
    return 0<=age<=MAX_AGE_SECONDS

def advance(state,feed,now):
    state.setdefault("open",{})
    state.setdefault("closed",[])
    state.setdefault("seen",[])
    if not isinstance(feed,dict) or feed.get("verified") is not True:
        state["status"]="Blocked: no verified execution feed"
        return state
    events=feed.get("events")
    if not isinstance(events,list):
        state["status"]="Blocked: invalid execution feed"
        return state

    parsed=[]
    for event in events:
        if not isinstance(event,dict) or not isinstance(event.get("time"),str):
            continue
        try:
            parsed.append((stamp(event["time"]),event))
        except (ValueError,TypeError,AttributeError):
            continue

    for event_time,event in sorted(parsed,key=lambda pair:pair[0]):
        if event_time>now or (now-event_time).total_seconds()>MAX_AGE_SECONDS:
            continue
        local_day=event_time.astimezone(ZoneInfo("Asia/Kolkata")).date().isoformat()
        if not WINDOW_START<=local_day<=WINDOW_END:
            continue
        event_id=event.get("id")
        source=event.get("source")
        category=event.get("category")
        symbol=event.get("symbol")
        price=event.get("price")
        if (event.get("verified") is not True or not isinstance(event_id,str) or not event_id.strip()
            or not isinstance(source,str) or not source.strip() or category not in CATEGORIES
            or not isinstance(symbol,str) or not symbol.strip() or not positive(price)):
            continue
        if event_id in state["seen"]:
            continue

        state["seen"].append(event_id)
        key=category+":"+symbol
        position=state["open"].get(key)
        if position:
            position["mark"]=price
            position["last_time"]=event["time"]
            reason=None
            if price<=position["stop"]:
                reason="stop"
            elif price>=position["target"]:
                reason="target"
            elif event.get("action")=="SELL" and fresh_signal(event,event_time):
                reason="session close" if category=="intraday" and event.get("session_close") is True else "exit signal"
            if reason:
                proceeds=position["qty"]*price*.998
                state["closed"].append(dict(
                    position,exit=price,exit_time=event["time"],exit_source=source,
                    reason=reason,pnl=round(proceeds-position["cost"],2)
                ))
                del state["open"][key]
        elif (event.get("action")=="BUY" and fresh_signal(event,event_time)
              and positive(event.get("stop")) and positive(event.get("target"))
              and event["stop"]<price<event["target"]):
            quantity=int(10000/(price*1.002))
            if quantity:
                state["open"][key]=dict(
                    symbol=symbol,category=category,qty=quantity,entry=price,mark=price,
                    cost=quantity*price*1.002,stop=event["stop"],target=event["target"],
                    entry_time=event["time"],signal_time=event["signal_time"],
                    last_time=event["time"],source=source
                )
    state["status"]="Verified-feed events processed; coverage limited to supplied observations"
    return state

def main():
    path=ROOT/"auto_paper_state.json"
    state=json.loads(path.read_text()) if path.exists() else {"open":{},"closed":[],"seen":[]}
    feedpath=ROOT/"verified_paper_feed.json"
    now=datetime.now(timezone.utc)
    try:
        feed=json.loads(feedpath.read_text()) if feedpath.exists() else None
        state=advance(state,feed,now)
    except (ValueError,KeyError,TypeError) as exc:
        state=json.loads(path.read_text()) if path.exists() else {"open":{},"closed":[],"seen":[]}
        state["status"]="Blocked: invalid feed"
    state["checked_at"]=now.isoformat()
    path.write_text(json.dumps(state,indent=2)+"\n")

if __name__=="__main__":
    main()
