import unittest
from auto_paper import advance,stamp

def empty_state():
    return {"open":{},"closed":[],"seen":[]}

def event(event_id="1",time="2026-11-27T05:00:00Z",**extra):
    value=dict(
        id=event_id,time=time,signal_time="2026-11-27T04:59:00Z",
        verified=True,eligible=True,source="synthetic test fixture",
        category="short",symbol="TEST",price=100,entry_price=100,stop=95,target=110,action="BUY"
    )
    value.update(extra)
    return value

class TestPaper(unittest.TestCase):
    def setUp(self):
        self.now=stamp("2026-11-27T05:05:00Z")

    def test_buy_then_verified_price_hits_target(self):
        state=empty_state()
        feed={"verified":True,"mode":"delayed_observation_only","events":[event()]}
        advance(state,feed,self.now)
        advance(state,feed,self.now)
        self.assertEqual(len(state["open"]),1)
        position=state["open"]["short:TEST"]
        self.assertLessEqual(position["cost"],10000)
        self.assertEqual(len(state["seen"]),1)

        quote=event("2","2026-11-27T05:04:00Z",price=111,action="QUOTE",eligible=False)
        advance(state,{"verified":True,"mode":"delayed_observation_only","events":[quote]},self.now)
        self.assertFalse(state["open"])
        self.assertEqual(state["closed"][0]["reason"],"target observed")
        self.assertGreater(state["closed"][0]["pnl"],0)

    def test_buy_requires_explicit_eligibility_and_fresh_signal(self):
        state=empty_state()
        ineligible=event("1",eligible=False)
        stale=event("2",signal_time="2026-11-26T03:00:00Z")
        advance(state,{"verified":True,"events":[ineligible,stale]},self.now)
        self.assertFalse(state["open"])

    def test_sell_signal_must_be_explicitly_eligible_and_fresh(self):
        state=empty_state()
        advance(state,{"verified":True,"events":[event()]},self.now)
        ineligible=event("2","2026-11-27T05:03:00Z",action="SELL",eligible=False,
                         signal_time="2026-11-27T05:02:30Z",price=99)
        advance(state,{"verified":True,"events":[ineligible]},self.now)
        self.assertIn("short:TEST",state["open"])

        eligible=event("3","2026-11-27T05:04:00Z",action="SELL",eligible=True,
                       signal_time="2026-11-27T05:03:30Z",price=99)
        advance(state,{"verified":True,"events":[eligible]},self.now)
        self.assertFalse(state["open"])
        self.assertEqual(state["closed"][0]["reason"],"SELL signal")

    def test_missing_or_unverified_feed_fails_closed(self):
        state=empty_state()
        advance(state,None,self.now)
        self.assertFalse(state["open"])
        self.assertIn("Blocked",state["status"])
        advance(state,{"verified":False,"events":[event()]},self.now)
        self.assertFalse(state["open"])

    def test_stale_future_and_out_of_window_events_are_ignored(self):
        state=empty_state()
        old=event("old","2026-11-27T04:00:00Z")
        future=event("future","2026-11-27T05:06:00Z")
        outside=event("outside","2026-12-27T05:00:00Z")
        advance(state,{"verified":True,"events":[old,future,outside]},self.now)
        self.assertFalse(state["open"])

    def test_invalid_risk_levels_and_categories_are_ignored(self):
        state=empty_state()
        bad_levels=event("1",stop=101,target=100)
        bad_category=event("2",category="swing")
        advance(state,{"verified":True,"events":[bad_levels,bad_category]},self.now)
        self.assertFalse(state["open"])

    def test_malformed_event_is_skipped_without_opening_a_position(self):
        state=empty_state()
        advance(state,{"verified":True,"events":[None,{"time":"not-a-time"},event()]},self.now)
        self.assertEqual(len(state["open"]),1)

if __name__=="__main__":
    unittest.main()
