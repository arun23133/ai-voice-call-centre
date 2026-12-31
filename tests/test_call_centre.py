import math
import tempfile
import unittest
from pathlib import Path

from voice_call_centre import CallCentreService, analyse_transcript
from voice_call_centre.demo_data import seed_demo
from voice_call_centre.errors import (ConflictError, NotFoundError,
                                      ValidationError)
from voice_call_centre.store import JsonStore

GOOD_TX = ("Agent: Hello, this is the demo team calling from Example Co. "
           "This call may be recorded with your consent.\n"
           "Customer: Thank you, great, I am happy.\n"
           "Agent: I can help you upgrade. Anything else?\n"
           "Customer: Perfect, thanks.")


def make_svc():
    svc = CallCentreService()
    camp = svc.create_campaign({"name": "Sales", "direction": "outbound",
                                "required_skill": "sales",
                                "calling_start_hour": 9,
                                "calling_end_hour": 21})
    agent = svc.create_agent({"name": "Asha", "skills": ["sales"],
                              "capacity": 1})
    contact = svc.add_contact({"name": "Demo One",
                               "phone": "+91 90000 11111", "consent": True})
    return svc, camp, agent, contact


class TestCampaignsAgentsContacts(unittest.TestCase):
    def test_create_campaign_defaults(self):
        svc, camp, _, _ = make_svc()
        self.assertEqual(camp["status"], "active")
        self.assertEqual(camp["max_attempts"], 3)

    def test_campaign_bad_direction(self):
        svc = CallCentreService()
        with self.assertRaises(ValidationError):
            svc.create_campaign({"name": "X", "direction": "sideways"})

    def test_campaign_bad_hours(self):
        svc = CallCentreService()
        with self.assertRaises(ValidationError):
            svc.create_campaign({"name": "X", "calling_start_hour": 21,
                                 "calling_end_hour": 9})

    def test_campaign_bool_priority_rejected(self):
        svc = CallCentreService()
        with self.assertRaises(ValidationError):
            svc.create_campaign({"name": "X", "priority": True})

    def test_campaign_status_pause(self):
        svc, camp, _, _ = make_svc()
        out = svc.set_campaign_status(camp["id"], "paused")
        self.assertEqual(out["status"], "paused")

    def test_agent_bad_status(self):
        svc = CallCentreService()
        with self.assertRaises(ValidationError):
            svc.create_agent({"name": "A", "status": "sleeping"})

    def test_contact_bad_phone(self):
        svc = CallCentreService()
        with self.assertRaises(ValidationError):
            svc.add_contact({"name": "A", "phone": "call-me", "consent": True})

    def test_contact_duplicate_phone_conflict(self):
        svc, _, _, _ = make_svc()
        with self.assertRaises(ConflictError):
            svc.add_contact({"name": "B", "phone": "+91 90000 11111",
                             "consent": True})

    def test_unknown_campaign_404(self):
        svc = CallCentreService()
        with self.assertRaises(NotFoundError):
            svc.get_campaign("camp-9999")


class TestCompliance(unittest.TestCase):
    def test_allowed_inside_hours_with_consent(self):
        svc, camp, _, contact = make_svc()
        out = svc.check_compliance(camp["id"], contact["id"], hour=11)
        self.assertTrue(out["allowed"])

    def test_dnd_blocks(self):
        svc, camp, _, contact = make_svc()
        svc.add_dnd(contact["phone"], "opted out")
        out = svc.check_compliance(camp["id"], contact["id"], hour=11)
        self.assertIn("on_do_not_call_list", out["reasons"])

    def test_no_consent_blocks_outbound(self):
        svc, camp, _, _ = make_svc()
        c = svc.add_contact({"name": "No", "phone": "+91 90000 22222",
                             "consent": False})
        out = svc.check_compliance(camp["id"], c["id"], hour=11)
        self.assertIn("no_consent_for_outbound", out["reasons"])

    def test_inbound_needs_no_consent(self):
        svc, _, _, _ = make_svc()
        inbound = svc.create_campaign({"name": "In", "direction": "inbound",
                                       "calling_start_hour": 0,
                                       "calling_end_hour": 24})
        c = svc.add_contact({"name": "No", "phone": "+91 90000 33333",
                             "consent": False})
        self.assertTrue(
            svc.check_compliance(inbound["id"], c["id"], hour=3)["allowed"])

    def test_outside_calling_hours_blocks(self):
        svc, camp, _, contact = make_svc()
        out = svc.check_compliance(camp["id"], contact["id"], hour=23)
        self.assertIn("outside_calling_hours", out["reasons"])

    def test_paused_campaign_blocks(self):
        svc, camp, _, contact = make_svc()
        svc.set_campaign_status(camp["id"], "paused")
        out = svc.check_compliance(camp["id"], contact["id"], hour=11)
        self.assertIn("campaign_not_active", out["reasons"])

    def test_dnd_remove_and_missing(self):
        svc, _, _, contact = make_svc()
        svc.add_dnd(contact["phone"])
        self.assertTrue(svc.remove_dnd(contact["phone"])["removed"])
        with self.assertRaises(NotFoundError):
            svc.remove_dnd(contact["phone"])

    def test_enqueue_blocked_call_recorded_not_queued(self):
        svc, camp, _, contact = make_svc()
        svc.add_dnd(contact["phone"])
        call = svc.enqueue_call({"campaign_id": camp["id"],
                                 "contact_id": contact["id"], "hour": 11})
        self.assertEqual(call["status"], "blocked_compliance")
        self.assertTrue(call["simulated"])


class TestQueueRoutingLifecycle(unittest.TestCase):
    def test_enqueue_and_route(self):
        svc, camp, agent, contact = make_svc()
        call = svc.enqueue_call({"campaign_id": camp["id"],
                                 "contact_id": contact["id"], "hour": 11})
        routed = svc.route_next()
        self.assertEqual(routed["assigned"]["id"], call["id"])
        self.assertEqual(routed["agent_id"], agent["id"])
        self.assertEqual(routed["assigned"]["status"], "ringing")

    def test_route_empty_queue(self):
        svc, *_ = make_svc()
        self.assertIsNone(svc.route_next()["assigned"])

    def test_route_respects_skill(self):
        svc, camp, agent, contact = make_svc()
        svc.set_agent_status(agent["id"], "offline")
        svc.create_agent({"name": "BillingOnly", "skills": ["billing"]})
        svc.enqueue_call({"campaign_id": camp["id"],
                          "contact_id": contact["id"], "hour": 11})
        self.assertIsNone(svc.route_next()["assigned"])

    def test_route_respects_capacity(self):
        svc, camp, agent, contact = make_svc()
        c2 = svc.add_contact({"name": "Two", "phone": "+91 90000 44444",
                              "consent": True})
        svc.enqueue_call({"campaign_id": camp["id"],
                          "contact_id": contact["id"], "hour": 11})
        svc.enqueue_call({"campaign_id": camp["id"], "contact_id": c2["id"],
                          "hour": 11})
        self.assertIsNotNone(svc.route_next()["assigned"])
        self.assertIsNone(svc.route_next()["assigned"])  # capacity 1

    def test_route_priority_order(self):
        svc, camp, agent, contact = make_svc()
        c2 = svc.add_contact({"name": "Two", "phone": "+91 90000 44444",
                              "consent": True})
        svc.enqueue_call({"campaign_id": camp["id"],
                          "contact_id": contact["id"], "hour": 11,
                          "priority": 2})
        high = svc.enqueue_call({"campaign_id": camp["id"],
                                 "contact_id": c2["id"], "hour": 11,
                                 "priority": 9})
        self.assertEqual(svc.route_next()["assigned"]["id"], high["id"])

    def test_full_lifecycle_and_recording(self):
        svc, camp, agent, contact = make_svc()
        call = svc.enqueue_call({"campaign_id": camp["id"],
                                 "contact_id": contact["id"], "hour": 11})
        svc.route_next()
        svc.start_call(call["id"])
        done = svc.complete_call(call["id"], {
            "outcome": "connected", "duration_sec": 180,
            "transcript": GOOD_TX, "csat": 5})
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["analysis"]["sentiment"], "positive")
        self.assertIsNotNone(done["recording"])
        self.assertIn("no audio", done["recording"]["format"])

    def test_start_queued_call_conflict(self):
        svc, camp, _, contact = make_svc()
        call = svc.enqueue_call({"campaign_id": camp["id"],
                                 "contact_id": contact["id"], "hour": 11})
        with self.assertRaises(ConflictError):
            svc.start_call(call["id"])

    def test_complete_twice_conflict(self):
        svc, camp, _, contact = make_svc()
        call = svc.enqueue_call({"campaign_id": camp["id"],
                                 "contact_id": contact["id"], "hour": 11})
        svc.simulate_call(call["id"])
        with self.assertRaises(ConflictError):
            svc.complete_call(call["id"], {"outcome": "connected"})

    def test_max_attempts_enforced(self):
        svc = CallCentreService()
        camp = svc.create_campaign({"name": "S", "max_attempts": 1})
        contact = svc.add_contact({"name": "A", "phone": "+91 90000 55555",
                                   "consent": True})
        svc.enqueue_call({"campaign_id": camp["id"],
                          "contact_id": contact["id"], "hour": 11})
        with self.assertRaises(ConflictError):
            svc.enqueue_call({"campaign_id": camp["id"],
                              "contact_id": contact["id"], "hour": 11})

    def test_simulate_is_deterministic_and_labelled(self):
        outcomes = []
        for _ in range(2):
            svc, camp, _, contact = make_svc()
            call = svc.enqueue_call({"campaign_id": camp["id"],
                                     "contact_id": contact["id"], "hour": 11})
            done = svc.simulate_call(call["id"])
            outcomes.append((done["outcome"], done["duration_sec"]))
            self.assertTrue(done["simulated"])
        self.assertEqual(outcomes[0], outcomes[1])

    def test_nan_csat_rejected(self):
        svc, camp, _, contact = make_svc()
        call = svc.enqueue_call({"campaign_id": camp["id"],
                                 "contact_id": contact["id"], "hour": 11})
        svc.route_next()
        with self.assertRaises(ValidationError):
            svc.complete_call(call["id"], {"outcome": "connected",
                                           "csat": math.nan})

    def test_bool_duration_rejected(self):
        svc, camp, _, contact = make_svc()
        call = svc.enqueue_call({"campaign_id": camp["id"],
                                 "contact_id": contact["id"], "hour": 11})
        svc.route_next()
        with self.assertRaises(ValidationError):
            svc.complete_call(call["id"], {"duration_sec": True})


class TestAnalysis(unittest.TestCase):
    def test_positive_sentiment_and_purchase_intent(self):
        out = analyse_transcript(GOOD_TX)
        self.assertEqual(out["sentiment"], "positive")
        self.assertEqual(out["intent"], "purchase")

    def test_negative_billing_complaint(self):
        out = analyse_transcript(
            "Customer: I was charged twice on my bill, this is terrible "
            "and I am angry, I want a refund and to complain.")
        self.assertEqual(out["sentiment"], "negative")
        self.assertIn(out["intent"], ("billing", "complaint"))

    def test_qa_score_full_marks_transcript(self):
        out = analyse_transcript(GOOD_TX)
        self.assertGreaterEqual(out["qa_score"], 80)
        self.assertTrue(out["qa_checks"]["compliance_disclosure"])

    def test_missing_disclosure_flagged(self):
        out = analyse_transcript("Agent: Hello. Customer: Hi.")
        self.assertIn("missing_compliance_disclosure", out["flags"])

    def test_talk_ratio(self):
        out = analyse_transcript(
            "Agent: one two three four\nCustomer: five six")
        self.assertAlmostEqual(out["agent_talk_ratio"], 4 / 6, places=3)

    def test_empty_transcript_rejected(self):
        with self.assertRaises(ValidationError):
            analyse_transcript("   ")


class TestAnalyticsDemoPersistence(unittest.TestCase):
    def test_demo_seed_analytics(self):
        svc = CallCentreService()
        out = seed_demo(svc)
        a = out["analytics"]
        self.assertEqual(a["campaigns"], 3)
        self.assertEqual(out["blocked_compliance"], 2)  # no-consent + DND
        self.assertGreater(a["calls"], 0)
        self.assertIn("connect_rate", a)
        self.assertIn("csat_proxy", a)

    def test_demo_seed_idempotent(self):
        svc = CallCentreService()
        seed_demo(svc)
        self.assertTrue(seed_demo(svc)["already_seeded"])

    def test_analytics_empty(self):
        a = CallCentreService().analytics()
        self.assertEqual(a["connect_rate"], 0.0)
        self.assertIsNone(a["csat_avg"])

    def test_persistence_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            path = str(Path(td) / "data.json")
            svc = CallCentreService(JsonStore(path))
            seed_demo(svc)
            again = CallCentreService(JsonStore(path))
            self.assertEqual(again.analytics()["campaigns"], 3)
            self.assertTrue(seed_demo(again)["already_seeded"])

    def test_corrupt_store_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "bad.json"
            path.write_text("{not json")
            with self.assertRaises(ValueError):
                JsonStore(str(path))


if __name__ == "__main__":
    unittest.main()
