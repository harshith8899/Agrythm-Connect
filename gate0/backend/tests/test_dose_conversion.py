import sqlite3
import threading
import unittest
from types import SimpleNamespace

from weathercall.dose_conversion import calculate, calculate_for_call, ConversionHold, ensure_schema, verified_reply


def approved(*items):
    return {"status": "approved", "prescription_id": "RX-1", "farmer_id": "demo",
            "field_id": "plot-a", "approved_by": "demo agronomist", "items": list(items)}


def item(product="Demo liquid", dose="2", units="L/200 L"):
    return {"product": product, "dose": dose, "units": units, "method": "mock foliar application"}


class CalculatorTest(unittest.TestCase):
    def calc(self, rx=None, **kw):
        return calculate(rx or approved(item()), **dict(
            {"product": "Demo liquid", "quantity": "15", "unit": "L", "confirmed": True}, **kw))

    def test_200_l_to_15_l(self):
        self.assertEqual(self.calc()["amount"], "150")
        self.assertEqual(self.calc()["unit"], "mL")
        self.assertEqual(self.calc(quantity=200)["amount"], "2")
        self.assertEqual(self.calc(quantity=200)["unit"], "L")
        self.assertEqual(self.calc(quantity=15000, unit="ml")["amount"], "150")

    def test_small_dose_exact(self):
        rx = approved(item(dose="50", units="mL per 200 litres"))
        self.assertEqual(self.calc(rx)["amount"], "3.75")
        self.assertEqual(self.calc(rx, output_unit="litre")["amount"], "0.00375")

    def test_product_specific_scaling(self):
        rx = approved(item(), item("Demo powder", "4", "kg per 200 L"))
        out = self.calc(rx, product="Demo powder")
        self.assertEqual((out["amount"], out["unit"], out["basis_quantity"]), ("300", "g", "15"))
        self.assertEqual(self.calc(rx)["amount"], "150")
        self.assertIn("Demo powder", out["say"])

    def test_per_litre(self):
        rx = approved(item(dose="2", units="ml/L"))
        self.assertEqual(self.calc(rx)["amount"], "30")
        self.assertIn("15 L of water", self.calc(rx)["say"])

    def test_per_acre_with_verified_plot(self):
        rx = approved(item(dose="400", units="g/acre"))
        self.assertEqual(self.calc(rx, quantity="2.5", unit="acre", plot_area_acres=3)["amount"], "1")
        self.assertEqual(self.calc(rx, quantity="2.5", unit="acre", plot_area_acres=3)["unit"], "kg")
        for area in (None, 2):
            with self.assertRaises(ConversionHold):
                self.calc(rx, quantity="2.5", unit="acre", plot_area_acres=area)

    def test_ambiguous_rate(self):
        for dose, units in (("2", "L"), ("2-3", "ml/L"), ("2", "L/barrel"),
                            ("2 ml/L or 3 ml/L", ""), ("2", "L per acre of water"),
                            ("0", "ml/L"), ("1", "tsp/L")):
            with self.subTest(dose=dose, units=units), self.assertRaises(ConversionHold):
                self.calc(approved(item(dose=dose, units=units)))

    def test_invalid_quantities(self):
        for v in (0, -1, True, "15 or 20", "NaN", "Infinity", "1e2", "100000000000000000"):
            with self.subTest(v=v), self.assertRaises(ConversionHold):
                self.calc(quantity=v)

    def test_no_rounding(self):
        with self.assertRaises(ConversionHold):
            self.calc(approved(item(dose="1", units="g/3 L")), quantity="1")

    def test_wrong_dimension_or_product(self):
        for kw in ({"unit": "kg"}, {"unit": "acre"}, {"output_unit": "g"},
                   {"product": "Demo"}, {"product": "Other product"}, {"confirmed": "true"}):
            with self.subTest(kw=kw), self.assertRaises(ConversionHold):
                self.calc(**kw)

    def test_wrong_item_plot_and_missing_method(self):
        for i in (dict(item(), field_id="another-plot"), dict(item(), method="unknown")):
            with self.assertRaises(ConversionHold):
                self.calc(approved(i))

    def test_duplicate_names_and_unapproved_prescription(self):
        with self.assertRaises(ConversionHold):
            self.calc(approved(item(), item(dose="4")))
        for key, value in (("status", "draft"), ("field_id", ""), ("approved_by", ""), ("prescription_id", "")):
            rx = approved(item())
            rx[key] = value
            with self.assertRaises(ConversionHold):
                self.calc(rx)


class AgentToolTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE visit_calls(event_id, status, one_way, attempts)")
        self.db.execute("INSERT INTO visit_calls VALUES ('event1', 'calling', 0, 1)")
        ensure_schema(self.db)
        self.ev = {"farmer_id": "demo", "cycle_id": "cycle-a", "visit_id": "RX-1", "event_type": "prescription_approved"}
        self.packet = SimpleNamespace(active=True, consent=True, farmer_id="demo", cycle_id="cycle-a",
                                      prescription_id="RX-1", prescription_status="approved")
        self.ctx = dict(farmer_id="demo", prescription_id="RX-1", prescription_status="approved",
                        field_id="plot-a", prescription_approved_by="demo agronomist", prescription_items=[item()])
        self.visits = SimpleNamespace(dose_tool_enabled=True, tool_token="test-token", lock=threading.Lock(),
                                      db=self.db, _row=lambda ref: self.ev if ref == "event1" else {},
                                      _packet=lambda ev: self.packet, _audit_ctx=lambda ev, p: self.ctx)
        self.body = dict(call_ref="event1", product="Demo liquid", quantity=15, unit="L", confirmed=True)

    def call(self, token="test-token", **kw):
        return calculate_for_call(self.visits, dict(self.body, **kw), token)

    def test_active_authorized_call(self):
        code, response = self.call()
        self.assertEqual(code, 200)
        self.assertEqual(response["decision"], "Approved")
        self.assertEqual(response["amount"], "150")
        self.assertNotIn("farmer_id", response)

    def test_verified_audit_exact_attempt_and_context(self):
        reply = self.call()[1]["say"]
        self.assertTrue(verified_reply(self.visits, "event1", self.ctx, reply))
        self.assertFalse(verified_reply(self.visits, "event1", self.ctx, reply.replace("150", "250")))
        self.assertFalse(verified_reply(self.visits, "event1", self.ctx, reply + " Apply another product."))
        self.assertFalse(verified_reply(self.visits, "other", self.ctx, reply))
        changed = dict(self.ctx, prescription_items=[item(dose="3")])
        self.assertFalse(verified_reply(self.visits, "event1", changed, reply))
        self.db.execute("UPDATE visit_calls SET attempts=2")
        self.assertFalse(verified_reply(self.visits, "event1", self.ctx, reply))

    def test_fails_closed_auth(self):
        self.assertEqual(self.call(token="wrong")[0], 401)
        self.assertEqual(self.call(call_ref="other")[0], 404)
        self.visits.dose_tool_enabled = False
        self.assertEqual(self.call()[0], 503)

    def test_rejects_agent_supplied_rates(self):
        self.assertEqual(self.call(prescription=approved(item(dose="12")))[0], 400)
        self.assertEqual(self.call(dose="12")[0], 400)

    def test_inactive_and_one_way_call(self):
        self.db.execute("UPDATE visit_calls SET status='completed'")
        self.assertEqual(self.call()[0], 404)
        self.db.execute("UPDATE visit_calls SET status='calling', one_way=1")
        self.assertEqual(self.call()[0], 404)

    def test_other_call_type(self):
        self.ev["event_type"] = "visit_completed"
        self.assertEqual(self.call()[0], 404)

    def test_stale_or_ineligible_packet(self):
        for key, value in (("consent", False), ("active", False), ("cycle_id", "other"),
                           ("prescription_id", "RX-2"), ("farmer_id", "other"),
                           ("prescription_status", "draft")):
            old = getattr(self.packet, key)
            setattr(self.packet, key, value)
            self.assertEqual(self.call()[1]["decision"], "Clarify")
            setattr(self.packet, key, old)

    def test_unconfirmed_and_context_changed(self):
        self.assertEqual(self.call(confirmed=False)[1]["decision"], "Clarify")
        self.ctx["prescription_id"] = "RX-2"
        self.assertEqual(self.call()[1]["decision"], "Clarify")


if __name__ == "__main__":
    unittest.main()
