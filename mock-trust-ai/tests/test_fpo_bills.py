"""Regression and end-to-end tests for ACK-121 (Role panels, FPO bills, OCR check, calls, 6h reminders)."""
from __future__ import annotations

import base64
import io
import json
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

HERE = Path(__file__).resolve()
BACKEND = HERE.parents[2] / "gate0" / "backend"
sys.path[:0] = [str(BACKEND / "trust_ai_demo"), str(BACKEND)]

from fpo_bills import (  # noqa: E402
    parse_printed_bill_text,
    run_tesseract_ocr,
    validate_and_decode_image,
)
from mock_trust_ai import MockTrustAI  # noqa: E402
from server import make_handler  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))


class Clock:
    def __init__(self, start: datetime | None = None):
        self.t = start or datetime(2026, 12, 10, 9, 0, 0, tzinfo=IST)

    def __call__(self) -> datetime:
        return self.t

    def advance(self, **kwargs) -> datetime:
        self.t = self.t + timedelta(**kwargs)
        return self.t


def make_png_data_url() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (64, 32), "white").save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def printed_bill_ta_f001(qty_text: str = "250 ml", total_text: str = "480.00", bill_date: str = "2026-12-10") -> str:
    return (
        "AGRYTHM FPO AGRI STORE\n"
        "Farmer: Prakash Gowda (TA-F001)\n"
        f"Bill Date: {bill_date}\n"
        f"Item: Azoxystrobin 23% SC | Qty: {qty_text} | Amount: Rs {total_text}\n"
        f"Total: Rs {total_text}\n"
    )


def make_app(tmp_path: Path, *, clock: Clock | None = None, ocr_fn=None, env: dict | None = None) -> MockTrustAI:
    clk = clock or Clock()
    e = {"MOCK_CALL_MODE": "simulated", **(env or {})}
    return MockTrustAI(
        db_target=tmp_path / "mock.db",
        state_path=tmp_path / "state.json",
        env=e,
        now=clk,
        background=False,
        ocr_fn=ocr_fn,
    )


def _http_json(url: str, *, method: str = "GET", body: dict | None = None, headers: dict | None = None):
    hdrs = dict(headers or {})
    raw = None
    if body is not None:
        hdrs.setdefault("Content-Type", "application/json")
        raw = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=raw, method=method, headers=hdrs)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
    try:
        with opener(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


def test_matching_printed_bill_auto_verifies_and_creates_single_call(tmp_path):
    app = make_app(tmp_path, ocr_fn=lambda *_a: (True, printed_bill_ta_f001(), ""))
    try:
        bill, dup = app.submit_fpo_bill(
            "TA-F001",
            {
                "image_data": make_png_data_url(),
                "fulfilment_mode": "pickup",
                "idempotency_key": "k-f001-pickup",
            },
            role="fpo",
            actor="Basavaraj K",
        )
        assert dup is False
        assert bill["status"] == "Products Ready"
        assert bill["review_reasons"] == []
        assert bill["total_cost"] == 480.0
        assert len(bill["approved_items"]) == 1
        assert bill["approved_items"][0]["product"] == "Azoxystrobin 23% SC"
        assert bill["approved_items"][0]["quantity"] == 250.0
        assert bill["approved_items"][0]["unit"] == "ml"
        call = bill["simulated_call"]
        assert call is not None
        assert "Azoxystrobin 23% SC (250 ml)" in call["script"]
        assert "Rs 480" in call["script"]
        assert call["script"].endswith("Your products are ready for pickup at the FPO.")
        assert len(call["transcript"]) >= 2

        # Duplicate save with same idempotency_key must not create a second bill or call
        bill2, dup2 = app.submit_fpo_bill(
            "TA-F001",
            {
                "image_data": make_png_data_url(),
                "fulfilment_mode": "pickup",
                "idempotency_key": "k-f001-pickup",
            },
            role="fpo",
            actor="Basavaraj K",
        )
        assert dup2 is True
        assert bill2["bill_id"] == bill["bill_id"]
        rec = app.farmer("TA-F001")
        assert len(rec["bills"]) == 1
        assert len(rec["outcomes"]) == 1

        # Assigned agronomist is informed that the verified bill placed the farmer call
        agro_notifs = app.notifications(role="agronomist", actor="Kavya Hegde")
        assert agro_notifs["unread_count"] == 1
        assert agro_notifs["items"][0]["kind"] == "bill_call_placed"
        assert agro_notifs["items"][0]["bill_id"] == bill["bill_id"]
        app.ack_agronomist_notification(agro_notifs["items"][0]["id"], role="agronomist", actor="Kavya Hegde")
        assert app.notifications(role="agronomist", actor="Kavya Hegde")["unread_count"] == 0
    finally:
        app.close()


def test_delivery_scripts_use_fulfilment_date_never_bill_date(tmp_path):
    app = make_app(tmp_path, ocr_fn=lambda *_a: (True, printed_bill_ta_f001(bill_date="2026-12-01"), ""))
    try:
        dated, _ = app.submit_fpo_bill(
            "TA-F001",
            {
                "image_data": make_png_data_url(),
                "fulfilment_mode": "delivery",
                "delivery_date": "2026-12-15",
                "idempotency_key": "k-deliv-dated",
            },
            role="fpo",
            actor="Basavaraj K",
        )
        assert dated["status"] == "Products Ready"
        assert dated["bill_date"] == "2026-12-01"
        assert dated["simulated_call"]["script"].endswith("Your products will be delivered by 2026-12-15.")

        undated, _ = app.submit_fpo_bill(
            "TA-F001",
            {
                "image_data": make_png_data_url(),
                "fulfilment_mode": "delivery",
                "delivery_date": "",
                "idempotency_key": "k-deliv-undated",
            },
            role="fpo",
            actor="Basavaraj K",
        )
        assert undated["status"] == "Products Ready"
        assert undated["simulated_call"]["script"].endswith("Your products will be delivered soon.")
        assert "2026-12-01" not in undated["simulated_call"]["script"]
    finally:
        app.close()


def test_spray_dose_is_never_matched_as_purchase_quantity(tmp_path):
    # TA-F002 RX-002 only specifies spray doses, no purchase_quantity
    bill_text = (
        "AGRYTHM FPO AGRI STORE\n"
        "Farmer: Anitha Deshmukh (TA-F002)\n"
        "Bill Date: 2026-12-10\n"
        "Item: Thiamethoxam 12.6% + Lambda-cyhalothrin 9.5% ZC | Qty: 80 ml | Amount: Rs 360.00\n"
        "Total: Rs 360.00\n"
    )
    app = make_app(tmp_path, ocr_fn=lambda *_a: (True, bill_text, ""))
    try:
        bill, _ = app.submit_fpo_bill(
            "TA-F002",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup"},
            role="fpo",
            actor="Basavaraj K",
        )
        assert bill["status"] == "Needs Agronomist Review"
        assert bill["simulated_call"] is None
        assert any("explicit approved purchase quantity" in r for r in bill["review_reasons"])
        notifs = app.notifications(role="agronomist", actor="Vikram Kulkarni")
        assert notifs["unread_count"] == 1
        assert notifs["items"][0]["bill_id"] == bill["bill_id"]
    finally:
        app.close()


@pytest.mark.parametrize("case,ocr_result", [
    ("ocr_unavailable", (False, "", "Tesseract binary is not installed")),
    ("handwritten", (True, "Handwritten bill\nPrakash Gowda\nTotal Rs 480", "")),
    ("missing_total", (True, "Farmer: Prakash Gowda (TA-F001)\nItem: Azoxystrobin 23% SC | Qty: 250 ml", "")),
    ("qty_mismatch", (True, printed_bill_ta_f001(qty_text="100 ml"), "")),
])
def test_unreadable_or_mismatched_bills_route_to_review_with_bell_and_zero_calls(tmp_path, case, ocr_result):
    img = make_png_data_url()
    app = make_app(tmp_path, ocr_fn=lambda *_a: ocr_result)
    try:
        bill, _ = app.submit_fpo_bill(
            "TA-F001",
            {"image_data": img, "fulfilment_mode": "pickup", "idempotency_key": f"k-{case}"},
            role="fpo",
            actor="Basavaraj K",
        )
        assert bill["status"] == "Needs Agronomist Review"
        assert bill["image_data_url"].startswith("data:image/png;base64,")
        assert bill["simulated_call"] is None
        assert len(bill["review_reasons"]) >= 1
        assert app.farmer("TA-F001")["outcomes"] == []

        notifs = app.notifications(role="agronomist", actor="Kavya Hegde")
        assert notifs["unread_count"] == 1
        assert notifs["items"][0]["kind"] == "bill_review"
    finally:
        app.close()


def test_rbac_scoping_and_optional_fpo(tmp_path):
    app = make_app(tmp_path, ocr_fn=lambda *_a: (False, "", "OCR off"))
    try:
        # TA-F003 starts with no FPO assigned -> excluded from FPO Panel and FPO reads
        fpo_list = app.summaries(role="fpo", actor="Basavaraj K")
        assert {f["farmer_id"] for f in fpo_list} == {"TA-F001", "TA-F002"}
        with pytest.raises(PermissionError):
            app.farmer("TA-F003", role="fpo", actor="Basavaraj K")

        # Pending bill on TA-F001 assigned to Kavya Hegde
        bill, _ = app.submit_fpo_bill(
            "TA-F001",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup"},
            role="fpo",
            actor="Basavaraj K",
        )

        # Other agronomist, FPO, and Admin cannot approve
        with pytest.raises(PermissionError):
            app.approve_fpo_bill(
                bill["bill_id"],
                {"items": [{"product": "Azoxystrobin 23% SC", "quantity": 250, "unit": "ml"}], "total_cost": 480, "reason": "ok"},
                role="agronomist",
                actor="Vikram Kulkarni",
            )
        with pytest.raises(PermissionError):
            app.approve_fpo_bill(
                bill["bill_id"],
                {"items": [{"product": "Azoxystrobin 23% SC", "quantity": 250, "unit": "ml"}], "total_cost": 480},
                role="fpo",
                actor="Basavaraj K",
            )
        with pytest.raises(PermissionError):
            app.approve_fpo_bill(
                bill["bill_id"],
                {"items": [{"product": "Azoxystrobin 23% SC", "quantity": 250, "unit": "ml"}], "total_cost": 480},
                role="admin",
                actor="admin",
            )

        # FPO cannot modify advisory
        with pytest.raises(PermissionError):
            app.save_advisory("TA-F001", [{"product": "X", "dose": "1ml", "method": "spray", "timing": "now"}], role="fpo", actor="Basavaraj K")
    finally:
        app.close()


def test_mismatch_approval_reason_repeat_guard_and_version_drift(tmp_path):
    clk = Clock()
    app = make_app(tmp_path, clock=clk, ocr_fn=lambda *_a: (True, printed_bill_ta_f001(qty_text="100 ml"), ""))
    try:
        bill, _ = app.submit_fpo_bill(
            "TA-F001",
            {"image_data": make_png_data_url(), "fulfilment_mode": "delivery", "delivery_date": "2026-12-18"},
            role="fpo",
            actor="Basavaraj K",
        )
        assert bill["status"] == "Needs Agronomist Review"

        # Missing reason on mismatched quantities must fail
        with pytest.raises(ValueError, match="reason"):
            app.approve_fpo_bill(
                bill["bill_id"],
                {
                    "items": [{"product": "Azoxystrobin 23% SC", "quantity": 100, "unit": "ml"}],
                    "total_cost": 220,
                    "fulfilment_mode": "delivery",
                    "delivery_date": "2026-12-18",
                    "reason": "",
                },
                role="agronomist",
                actor="Kavya Hegde",
            )

        # Advisory edits while bill is pending trigger version drift guard before approval
        app.save_advisory(
            "TA-F001",
            [{"product": "Azoxystrobin 23% SC", "dose": "200 ml/acre", "purchase_quantity": 250, "purchase_unit": "ml", "method": "spray", "timing": "evening"}],
            notes="Updated spray note",
            role="agronomist",
            actor="Kavya Hegde",
        )
        app.approve_advisory("TA-F001", approved_by="Kavya Hegde", role="agronomist", actor="Kavya Hegde")

        refreshed_bill = app.bills.get_bill(bill["bill_id"])
        assert refreshed_bill["version_changed"] is True

        with pytest.raises(RuntimeError, match="Advisory changed"):
            app.approve_fpo_bill(
                bill["bill_id"],
                {
                    "items": [{"product": "Azoxystrobin 23% SC", "quantity": 100, "unit": "ml"}],
                    "total_cost": 220,
                    "reason": "100ml pack only available at store",
                },
                role="agronomist",
                actor="Kavya Hegde",
            )

        clk.advance(minutes=15)
        approved = app.approve_fpo_bill(
            bill["bill_id"],
            {
                "items": [{"product": "Azoxystrobin 23% SC", "quantity": 100, "unit": "ml"}],
                "total_cost": 220,
                "fulfilment_mode": "delivery",
                "delivery_date": "2026-12-18",
                "reason": "100ml pack accepted for first spray after v2 review",
                "acknowledge_version_change": True,
            },
            role="agronomist",
            actor="Kavya Hegde",
        )
        assert approved["status"] == "Products Ready"
        assert approved["approved_by"] == "Kavya Hegde"
        assert approved["approval_reason"] == "100ml pack accepted for first spray after v2 review"
        assert approved["simulated_call"]["script"].endswith("Your products will be delivered by 2026-12-18.")

        # Repeating approval never duplicates the simulated call
        again = app.approve_fpo_bill(bill["bill_id"], {"reason": "retry"}, role="agronomist", actor="Kavya Hegde")
        assert again["simulated_call"]["call_id"] == approved["simulated_call"]["call_id"]
        assert len(app.farmer("TA-F001")["outcomes"]) == 1
    finally:
        app.close()


def test_farmer_reassignment_transfers_open_cases_bills_and_preserves_closed_history(tmp_path):
    connect_calls = []

    def fake_urlopen(req, timeout=10):
        url = req.full_url
        method = req.get_method()
        payload = json.loads(req.data.decode("utf-8")) if req.data else None
        connect_calls.append((method, url, payload))

        class Resp:
            status = 200

            def __init__(self, obj):
                self._b = json.dumps(obj).encode("utf-8")

            def read(self):
                return self._b

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        if method == "GET" and "/api/cases?farmer_id=TA-F001" in url:
            return Resp([
                {"case_id": "C-OPEN-1", "farmer_id": "TA-F001", "call_state": "S12", "assigned_owner": "Kavya Hegde"},
                {"case_id": "C-CLOSED-1", "farmer_id": "TA-F001", "call_state": "S14", "assigned_owner": "Kavya Hegde"},
                {"case_id": "C-DONE-1", "farmer_id": "TA-F001", "call_state": "S04", "assigned_owner": "Kavya Hegde"},
            ])
        if method == "GET" and url.endswith("/api/cases?queue=actionable"):
            return Resp([
                {"case_id": "C-OPEN-1", "farmer_id": "TA-F001", "farmer_name": "Prakash Gowda", "call_state": "S12",
                 "call_state_display": "Awaiting Human", "assigned_owner": "Vikram Kulkarni", "escalation_reason": "Dose question", "updated_at": "2026-12-10T09:10:00+05:30"}
            ])
        if method == "POST" and "/api/cases/C-OPEN-1/assign" in url:
            return Resp({"case_id": "C-OPEN-1", "assigned_owner": payload["owner"]})
        return Resp({})

    clk = Clock()
    app = make_app(
        tmp_path,
        clock=clk,
        ocr_fn=lambda *_a: (False, "", "OCR off"),
        env={"CONNECT_BASE_URL": "http://mock-connect.local"},
    )
    app._open = fake_urlopen
    try:
        bill, _ = app.submit_fpo_bill(
            "TA-F001",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup"},
            role="fpo",
            actor="Basavaraj K",
        )
        clk.advance(hours=6)
        app.bills.check_six_hour_reminders()

        with pytest.raises(PermissionError):
            app.reassign_farmer_agronomist("TA-F001", "Vikram Kulkarni", role="agronomist", actor="Kavya Hegde")

        res = app.reassign_farmer_agronomist("TA-F001", "Vikram Kulkarni", reason="Territory handoff", role="admin", actor="admin")
        assert res["agronomist"] == "Vikram Kulkarni"
        assert res["reassigned_open_cases"] == 1

        assign_posts = [c for c in connect_calls if c[0] == "POST"]
        assert len(assign_posts) == 1
        assert "/api/cases/C-OPEN-1/assign" in assign_posts[0][1]
        assert assign_posts[0][2]["owner"] == "Vikram Kulkarni"

        # Vikram now sees TA-F001, bill notification, escalation, and queued reminder recipient; Kavya loses pending access
        assert {"TA-F001", "TA-F002", "TA-F003"} == {f["farmer_id"] for f in app.summaries(role="agronomist", actor="Vikram Kulkarni")}
        assert "TA-F001" not in [f["farmer_id"] for f in app.summaries(role="agronomist", actor="Kavya Hegde")]
        vikram_notifs = app.notifications(role="agronomist", actor="Vikram Kulkarni")
        assert {n["kind"] for n in vikram_notifs["items"]} == {"bill_review", "escalation"}

        updated_bill = app.bills.get_bill(bill["bill_id"])
        assert updated_bill["assigned_agronomist"] == "Vikram Kulkarni"
        assert updated_bill["whatsapp_reminder"]["recipient_agronomist"] == "Vikram Kulkarni"

        approved = app.approve_fpo_bill(
            bill["bill_id"],
            {"items": [{"product": "Azoxystrobin 23% SC", "quantity": 250, "unit": "ml"}], "total_cost": 480, "reason": ""},
            role="agronomist",
            actor="Vikram Kulkarni",
        )
        assert approved["status"] == "Products Ready"
        assert approved["approved_by"] == "Vikram Kulkarni"
    finally:
        app.close()


def test_six_hour_whatsapp_reminder_lifecycle_across_clock_restart_and_approval(tmp_path):
    clk = Clock(datetime(2026, 12, 10, 9, 0, 0, tzinfo=IST))
    app = make_app(tmp_path, clock=clk, ocr_fn=lambda *_a: (False, "", "OCR off"))
    try:
        # 1) Pending bill -> no reminder at 5h 59m, 1 reminder at 6h 00m, idempotent across restarts
        bill1, _ = app.submit_fpo_bill(
            "TA-F001",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "k-rem-1"},
            role="fpo",
            actor="Basavaraj K",
        )
        assert app.notifications(role="agronomist", actor="Kavya Hegde")["unread_count"] == 1

        clk.advance(hours=5, minutes=59)
        assert app.bills.check_six_hour_reminders() == []

        clk.advance(minutes=1)
        queued = app.bills.check_six_hour_reminders()
        assert len(queued) == 1
        assert queued[0]["reminder_id"] == f"WA-REM-{bill1['bill_id']}"
        assert queued[0]["status"] == "queued"
        assert queued[0]["status_note"] == "WhatsApp reminder queued · awaiting sender setup"

        # Repeated checks do not duplicate
        assert app.bills.check_six_hour_reminders() == []

        # Restart simulation (new MockTrustAI pointing to same SQLite file)
        app.close()
        app = make_app(tmp_path, clock=clk, ocr_fn=lambda *_a: (False, "", "OCR off"))
        assert app.bills.check_six_hour_reminders() == []
        dispatch = app.bills.prepare_whatsapp_dispatch(bill1["bill_id"])
        assert dispatch["send"] is True
        assert dispatch["recipient_agronomist"] == "Kavya Hegde"

        # Approval after queueing cancels the unsent job
        app.approve_fpo_bill(
            bill1["bill_id"],
            {"items": [{"product": "Azoxystrobin 23% SC", "quantity": 250, "unit": "ml"}], "total_cost": 480, "reason": ""},
            role="agronomist",
            actor="Kavya Hegde",
        )
        b1_after = app.bills.get_bill(bill1["bill_id"])
        assert b1_after["whatsapp_reminder"]["status"] == "cancelled"
        assert app.bills.prepare_whatsapp_dispatch(bill1["bill_id"])["send"] is False

        # 2) Enable FPO for TA-F003, submit bill, and approve BEFORE 6h -> skips the reminder completely
        app.set_farmer_fpo("TA-F003", fpo_available=True, fpo_operator="Basavaraj K", role="agronomist", actor="Vikram Kulkarni")
        bill2, _ = app.submit_fpo_bill(
            "TA-F003",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "k-rem-2"},
            role="fpo",
            actor="Basavaraj K",
        )
        clk.advance(hours=2)
        app.approve_fpo_bill(
            bill2["bill_id"],
            {
                "items": [
                    {"product": "Hexaconazole 5% EC", "quantity": 500, "unit": "ml"},
                    {"product": "Gypsum", "quantity": 200, "unit": "kg"},
                ],
                "total_cost": 1650,
                "reason": "",
            },
            role="agronomist",
            actor="Vikram Kulkarni",
        )
        clk.advance(hours=5)
        assert app.bills.check_six_hour_reminders() == []
        b2_after = app.bills.get_bill(bill2["bill_id"])
        assert b2_after["whatsapp_reminder"]["status"] == "skipped"
    finally:
        app.close()


def test_http_endpoints_role_panels_and_validation(tmp_path):
    clk = Clock()
    app = make_app(tmp_path, clock=clk, ocr_fn=lambda *_a: (True, printed_bill_ta_f001(qty_text="100 ml"), ""))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        with opener(f"{base}/", timeout=5) as r:
            html = r.read().decode("utf-8")
            assert r.status == 200
            assert '/panels.js' in html
            assert html.index('id="fpoBillSlot"') < html.index('id="advisoryWrap"')
            assert 'id="eventsCard"' in html
            assert 'id="detailGrid"' in html
            assert 'id="fpoSummarySlot"' in html
            assert 'id="fpoAvailChk"' in html
            assert 'id="fpoOpSel"' in html
        with opener(f"{base}/static/panels.js", timeout=5) as r:
            js = r.read().decode("utf-8")
            assert r.status == 200
            for label in ("Admin Panel", "Agronomist Panel", "FPO Panel", "Take Photo", "Upload Image", "Save Bill", "Reject Bill", "Pickup", "Delivery", "Reassign Agronomist", "Approved Advisory", "Farmer &amp; Crop Summary", "renderReadOnlyBill(b, false, f, true)"):
                assert label in js

        st, roles = _http_json(f"{base}/api/roles")
        assert st == 200
        assert set(roles["roles"]) == {"admin", "agronomist", "fpo"}

        # Unsupported MIME type rejected
        st, _ = _http_json(
            f"{base}/api/farmers/TA-F001/bills",
            method="POST",
            headers={"X-Mock-Role": "fpo", "X-Mock-Actor": "Basavaraj K"},
            body={"image_data": "data:application/pdf;base64,JVBERi0=", "fulfilment_mode": "pickup"},
        )
        assert st == 400

        # Valid mismatched bill uploaded via FPO HTTP endpoint -> 201 Needs Agronomist Review
        st, bill = _http_json(
            f"{base}/api/farmers/TA-F001/bills",
            method="POST",
            headers={"X-Mock-Role": "fpo", "X-Mock-Actor": "Basavaraj K"},
            body={"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "http-1"},
        )
        assert st == 201
        assert bill["status"] == "Needs Agronomist Review"

        # Non-assigned agronomist cannot approve via HTTP -> 403
        st, _ = _http_json(
            f"{base}/api/bills/{bill['bill_id']}/approve",
            method="POST",
            headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Vikram Kulkarni"},
            body={"items": [{"product": "Azoxystrobin 23% SC", "quantity": 100, "unit": "ml"}], "total_cost": 220, "reason": "ok"},
        )
        assert st == 403

        # Assigned agronomist approves with reason -> 200 Products Ready
        st, done = _http_json(
            f"{base}/api/bills/{bill['bill_id']}/approve",
            method="POST",
            headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Kavya Hegde"},
            body={
                "items": [{"product": "Azoxystrobin 23% SC", "quantity": 100, "unit": "ml"}],
                "total_cost": 220,
                "fulfilment_mode": "pickup",
                "reason": "Partial stock at FPO",
            },
        )
        assert st == 200
        assert done["status"] == "Products Ready"
        assert done["simulated_call"]["outcome"] == "Completed"
    finally:
        if srv is not None:
            srv.shutdown()
            srv.server_close()
        app.close()


def test_tesseract_adapter_and_image_size_limit(tmp_path):
    parsed = parse_printed_bill_text(printed_bill_ta_f001())
    assert parsed["farmer_id"] == "TA-F001"
    assert parsed["bill_date"] == "2026-12-10"
    assert parsed["items"] == [{"product": "Azoxystrobin 23% SC", "quantity": 250.0, "unit": "ml", "amount": 480.0}]
    assert parsed["total_cost"] == 480.0

    # Oversized payload (> 5 MB) is refused
    too_big = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * (5 * 1024 * 1024 + 10)).decode("ascii")
    with pytest.raises(ValueError, match="5 MB"):
        validate_and_decode_image(too_big)

    # Tesseract adapter executes CLI when available
    class Proc:
        returncode = 0
        stdout = printed_bill_ta_f001()
        stderr = ""

    with patch("fpo_bills.find_tesseract_cmd", return_value="tesseract"), patch("fpo_bills.subprocess.run", return_value=Proc()):
        ok, txt, err = run_tesseract_ocr(b"fake-png", "image/png")
    assert ok is True
    assert err == ""
    assert "Azoxystrobin 23% SC" in txt


def test_advisory_approval_notifies_fpo_only_when_fpo_available(tmp_path):
    app = make_app(tmp_path, ocr_fn=lambda *_a: (True, printed_bill_ta_f001(), ""))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    try:
        # 1) Farmer created WITHOUT FPO -> approving advisory does NOT notify FPO or expose farmer to FPO
        created = app.add_farmer("Mahesh", "Byadgi", fpo_available=False)
        fid_no_fpo = created["farmer_id"]
        app.approve_advisory(fid_no_fpo, approved_by="Kavya Hegde", role="agronomist", actor="Kavya Hegde")
        assert app.notifications(role="fpo", actor="Basavaraj K")["unread_count"] == 0
        assert fid_no_fpo not in [f["farmer_id"] for f in app.summaries(role="fpo", actor="Basavaraj K")]

        # 2) Toggle FPO ON for an approved advisory -> immediately notifies FPO so FPO can upload bill
        st, fpo_res = _http_json(
            f"{base}/api/farmers/{fid_no_fpo}/fpo",
            method="POST",
            headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Kavya Hegde"},
            body={"fpo_available": True, "fpo_operator": "Basavaraj K"},
        )
        assert st == 200
        assert fpo_res["fpo_available"] is True
        assert fpo_res["fpo_operator"] == "Basavaraj K"

        st, n_res = _http_json(
            f"{base}/api/notifications?role=fpo&actor=Basavaraj%20K",
        )
        assert st == 200
        assert n_res["unread_count"] == 1
        assert n_res["items"][0]["kind"] == "fpo_advisory_approved"
        assert n_res["items"][0]["farmer_id"] == fid_no_fpo
        assert n_res["items"][0]["action_label"] == "Upload Bill"

        # 3) Toggle FPO OFF again -> clears notification & removes farmer from FPO scope
        st, _ = _http_json(
            f"{base}/api/farmers/{fid_no_fpo}/fpo",
            method="POST",
            headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Kavya Hegde"},
            body={"fpo_available": False},
        )
        assert st == 200
        assert app.notifications(role="fpo", actor="Basavaraj K")["unread_count"] == 0
        assert fid_no_fpo not in [f["farmer_id"] for f in app.summaries(role="fpo", actor="Basavaraj K")]

        # 4) TA-F001 (with FPO) edits + approves advisory -> hidden while draft, FPO gets notification on approve, uploading bill resolves it
        app.save_advisory(
            "TA-F001",
            [{"product": "Azoxystrobin 23% SC", "dose": "200 ml/acre", "purchase_quantity": 250, "purchase_unit": "ml", "method": "spray", "timing": "evening"}],
            role="agronomist",
            actor="Kavya Hegde",
        )
        assert "TA-F001" not in [f["farmer_id"] for f in app.summaries(role="fpo", actor="Basavaraj K")]
        with pytest.raises(PermissionError):
            app.farmer("TA-F001", role="fpo", actor="Basavaraj K")
        st, _ = _http_json(
            f"{base}/api/farmers/TA-F001/advisory/approve",
            method="POST",
            headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Kavya Hegde"},
            body={"approved_by": "Kavya Hegde", "fpo_available": True, "fpo_operator": "Basavaraj K"},
        )
        assert st == 200
        assert "TA-F001" in [f["farmer_id"] for f in app.summaries(role="fpo", actor="Basavaraj K")]
        fpo_notifs = app.notifications(role="fpo", actor="Basavaraj K")
        assert fpo_notifs["unread_count"] == 1
        assert fpo_notifs["items"][0]["farmer_id"] == "TA-F001"
        assert fpo_notifs["items"][0]["advisory_version"] == 2

        st, _ = _http_json(
            f"{base}/api/farmers/TA-F001/bills",
            method="POST",
            headers={"X-Mock-Role": "fpo", "X-Mock-Actor": "Basavaraj K"},
            body={"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "k-fpo-ntf-done"},
        )
        assert st == 201
        assert app.notifications(role="fpo", actor="Basavaraj K")["unread_count"] == 0

        # 5) Assigning a new FPO name via Edit Farmer or Advisory syncs immediately into /api/roles and notifies new operator
        st, _ = _http_json(
            f"{base}/api/farmers/TA-F003/edit",
            method="POST",
            headers={"X-Mock-Role": "admin"},
            body={"values": {"farmers.fpo_operator": "Nagaraj FPO"}},
        )
        assert st == 200
        st, roles_after = _http_json(f"{base}/api/roles")
        assert st == 200
        assert "Nagaraj FPO" in roles_after["fpo_operators"]
        assert app.notifications(role="fpo", actor="Nagaraj FPO")["unread_count"] == 1
        assert "TA-F003" in [f["farmer_id"] for f in app.summaries(role="fpo", actor="Nagaraj FPO")]
    finally:
        if srv is not None:
            srv.shutdown()
            srv.server_close()
        app.close()


def test_gemini_api_ocr_auto_verifies_handles_unclear_and_failures(tmp_path):
    calls_seen = []

    def make_opener(mode: str):
        def fake_open(req, timeout=25):
            calls_seen.append((req.full_url, dict(req.header_items())))
            if mode == "http_429":
                raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)

            class Resp:
                status = 200

                def __init__(self, body: dict):
                    self._b = json.dumps(body).encode("utf-8")

                def read(self):
                    return self._b

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

            if mode == "matched":
                payload = {
                    "handwritten_or_unclear": False,
                    "raw_text": "Farmer: Prakash Gowda (TA-F001)\nItem: Azoxystrobin 23% SC | Qty: 250 ml | Amount: Rs 480\nTotal: Rs 480",
                    "farmer_ref": "Prakash Gowda (TA-F001)",
                    "farmer_id": "TA-F001",
                    "bill_date": "2026-12-10",
                    "items": [{"product": "Azoxystrobin 23% SC", "quantity": 250, "unit": "ml", "amount": 480}],
                    "total_cost": 480,
                }
            else:
                payload = {
                    "handwritten_or_unclear": True,
                    "raw_text": "blurred handwriting",
                    "farmer_ref": "Prakash",
                    "farmer_id": "",
                    "bill_date": "",
                    "items": [],
                    "total_cost": None,
                }
            return Resp({"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]})

        return fake_open

    # 1) Valid Gemini extraction -> Products Ready + call placed + agronomist informed
    app = make_app(tmp_path / "ok", env={"GEMINI_API_KEY": "test-gem-key", "GEMINI_OCR_MODEL": "gemini-3.5-flash-lite"})
    app._open = make_opener("matched")
    app.bills._open = app._open
    try:
        bill, _ = app.submit_fpo_bill(
            "TA-F001",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "k-gem-1"},
            role="fpo",
            actor="Basavaraj K",
        )
        assert bill["status"] == "Products Ready"
        assert bill["simulated_call"] is not None
        assert bill["simulated_call"]["script"].endswith("Your products are ready for pickup at the FPO.")
        assert len(calls_seen) == 1
        assert "gemini-3.5-flash-lite:generateContent" in calls_seen[0][0]
        assert "test-gem-key" not in calls_seen[0][0]
        assert dict((k.lower(), v) for k, v in calls_seen[0][1].items())["x-goog-api-key"] == "test-gem-key"
        notifs = app.notifications(role="agronomist", actor="Kavya Hegde")
        assert notifs["unread_count"] == 1
        assert notifs["items"][0]["kind"] == "bill_call_placed"
    finally:
        app.close()

    # 2) Handwritten / unclear bill from Gemini -> Needs Agronomist Review, zero calls
    app2 = make_app(tmp_path / "unclear", env={"GEMINI_API_KEY": "test-gem-key"})
    app2._open = make_opener("unclear")
    app2.bills._open = app2._open
    try:
        b2, _ = app2.submit_fpo_bill(
            "TA-F001",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "k-gem-2"},
            role="fpo",
            actor="Basavaraj K",
        )
        assert b2["status"] == "Needs Agronomist Review"
        assert b2["simulated_call"] is None
        assert app2.notifications(role="agronomist", actor="Kavya Hegde")["items"][0]["kind"] == "bill_review"
    finally:
        app2.close()

    # 3) Gemini API 429 rate-limit -> gracefully escalates to Needs Agronomist Review without crashing
    app3 = make_app(tmp_path / "err", env={"GEMINI_API_KEY": "test-gem-key"})
    app3._open = make_opener("http_429")
    app3.bills._open = app3._open
    try:
        with patch("fpo_bills.find_tesseract_cmd", return_value=""):
            b3, _ = app3.submit_fpo_bill(
                "TA-F001",
                {"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "k-gem-3"},
                role="fpo",
                actor="Basavaraj K",
            )
        assert b3["status"] == "Needs Agronomist Review"
        assert any("Gemini OCR failed (HTTP 429)" in r for r in b3["review_reasons"])
    finally:
        app3.close()

    # 4) Transient 503 on first model falls back cleanly to healthy sibling model
    app4 = make_app(tmp_path / "fb503", env={"GEMINI_API_KEY": "test-gem-key", "GEMINI_OCR_MODEL": "gemini-3.5-flash-lite"})
    seen_503 = []

    def opener_503_then_ok(req, timeout=25):
        seen_503.append(req.full_url)
        if "gemini-3.5-flash-lite" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 503, "High demand", {}, io.BytesIO(b'{"error":{"message":"High demand"}}'))
        return make_opener("matched")(req, timeout=timeout)

    app4._open = opener_503_then_ok
    app4.bills._open = app4._open
    try:
        b4, _ = app4.submit_fpo_bill(
            "TA-F001",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "k-gem-4"},
            role="fpo",
            actor="Basavaraj K",
        )
        assert b4["status"] == "Products Ready"
        assert len(seen_503) == 2
        assert "gemini-3.5-flash:generateContent" in seen_503[1]
    finally:
        app4.close()


def test_reject_bill_notifies_fpo_skips_reminder_and_migrates_old_table(tmp_path):
    clk = Clock(datetime(2026, 12, 10, 9, 0, 0, tzinfo=IST))
    # Seed an older 2-state CHECK constraint fpo_bills table first to verify in-place migration
    import sqlite3
    db_file = tmp_path / "mig.db"
    c = sqlite3.connect(db_file)
    c.execute("""
        CREATE TABLE fpo_bills(
          bill_id TEXT PRIMARY KEY, idempotency_key TEXT UNIQUE, farmer_id TEXT NOT NULL, farmer_name TEXT NOT NULL,
          advisory_id TEXT NOT NULL, advisory_version INT NOT NULL, fpo_operator TEXT DEFAULT '',
          assigned_agronomist TEXT DEFAULT '', fulfilment_mode TEXT NOT NULL CHECK (fulfilment_mode IN ('pickup', 'delivery')),
          delivery_date TEXT DEFAULT '', bill_date TEXT DEFAULT '', image_mime TEXT NOT NULL, image_data_url TEXT NOT NULL,
          image_sha256 TEXT NOT NULL, raw_ocr_text TEXT DEFAULT '', ocr_available INT NOT NULL DEFAULT 0,
          extracted_json TEXT NOT NULL, approved_items_json TEXT NOT NULL, total_cost REAL,
          status TEXT NOT NULL CHECK (status IN ('Needs Agronomist Review', 'Products Ready')),
          review_reasons TEXT NOT NULL, version_changed INT NOT NULL DEFAULT 0, approved_by TEXT DEFAULT '',
          approved_at TEXT DEFAULT '', approval_reason TEXT DEFAULT '', review_history TEXT NOT NULL,
          created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )
    """)
    c.commit()
    c.close()

    app = MockTrustAI(
        db_target=db_file,
        state_path=tmp_path / "state.json",
        env={"MOCK_CALL_MODE": "simulated"},
        now=clk,
        background=False,
        ocr_fn=lambda *_a: (True, printed_bill_ta_f001(qty_text="100 ml"), ""),
    )
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    try:
        bill, _ = app.submit_fpo_bill(
            "TA-F001",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "k-rej-1"},
            role="fpo",
            actor="Basavaraj K",
        )
        assert bill["status"] == "Needs Agronomist Review"

        # Non-assigned agronomist, Admin, and FPO cannot reject (403); empty reason fails (400)
        st, _ = _http_json(
            f"{base}/api/bills/{bill['bill_id']}/reject",
            method="POST",
            headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Vikram Kulkarni"},
            body={"reason": "Wrong item"},
        )
        assert st == 403
        st, _ = _http_json(
            f"{base}/api/bills/{bill['bill_id']}/reject",
            method="POST",
            headers={"X-Mock-Role": "admin"},
            body={"reason": "Wrong item"},
        )
        assert st == 403
        st, _ = _http_json(
            f"{base}/api/bills/{bill['bill_id']}/reject",
            method="POST",
            headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Kavya Hegde"},
            body={"reason": ""},
        )
        assert st == 400

        # Assigned agronomist rejects bill with reason -> zero calls, FPO notified, 6h reminder skipped
        st, rej = _http_json(
            f"{base}/api/bills/{bill['bill_id']}/reject",
            method="POST",
            headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Kavya Hegde"},
            body={"reason": "Billed wrong product quantity (100 ml instead of 250 ml)"},
        )
        assert st == 200
        assert rej["status"] == "Rejected"
        assert rej["simulated_call"] is None
        assert rej["whatsapp_reminder"]["status"] == "skipped"
        assert app.farmer("TA-F001")["outcomes"] == []
        assert app.notifications(role="agronomist", actor="Kavya Hegde")["unread_count"] == 0

        # Cannot approve a rejected bill later
        st, _ = _http_json(
            f"{base}/api/bills/{bill['bill_id']}/approve",
            method="POST",
            headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Kavya Hegde"},
            body={"items": [{"product": "Azoxystrobin 23% SC", "quantity": 250, "unit": "ml"}], "total_cost": 480, "reason": "late"},
        )
        assert st == 409

        clk.advance(hours=7)
        assert app.bills.check_six_hour_reminders() == []

        fpo_notifs = app.notifications(role="fpo", actor="Basavaraj K")
        assert fpo_notifs["unread_count"] == 1
        assert fpo_notifs["items"][0]["kind"] == "fpo_bill_rejected"
        assert fpo_notifs["items"][0]["action_label"] == "Upload Corrected Bill"

        # FPO uploads a matching corrected bill -> clears rejection alert & moves to Products Ready
        app.bills.ocr_fn = lambda *_a: (True, printed_bill_ta_f001(qty_text="250 ml"), "")
        fixed, _ = app.submit_fpo_bill(
            "TA-F001",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "k-rej-fixed"},
            role="fpo",
            actor="Basavaraj K",
        )
        assert fixed["status"] == "Products Ready"
        assert fixed["simulated_call"] is not None
        assert app.notifications(role="fpo", actor="Basavaraj K")["unread_count"] == 0

        # Cannot reject after Products Ready (409)
        st, _ = _http_json(
            f"{base}/api/bills/{fixed['bill_id']}/reject",
            method="POST",
            headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Kavya Hegde"},
            body={"reason": "Too late"},
        )
        assert st == 409
    finally:
        if srv is not None:
            srv.shutdown()
            srv.server_close()
        app.close()


def test_unacknowledged_bill_call_notifies_agronomist_and_compact_card_labels(tmp_path):
    # TA-F002 has call_scenario='no_answer'; give it explicit purchase_quantity so OCR auto-verifies
    app = make_app(
        tmp_path,
        ocr_fn=lambda *_a: (
            True,
            (
                "AGRYTHM FPO AGRI STORE\n"
                "Farmer: Anitha Deshmukh (TA-F002)\n"
                "Bill Date: 2026-12-10\n"
                "Item: Thiamethoxam 12.6% + Lambda-cyhalothrin 9.5% ZC | Qty: 100 ml | Amount: Rs 360.00\n"
                "Total: Rs 360.00\n"
            ),
            "",
        ),
    )
    try:
        app.save_advisory(
            "TA-F002",
            [{
                "product": "Thiamethoxam 12.6% + Lambda-cyhalothrin 9.5% ZC",
                "dose": "80 ml per acre",
                "purchase_quantity": 100,
                "purchase_unit": "ml",
                "method": "spray",
                "timing": "morning",
            }],
            role="agronomist",
            actor="Vikram Kulkarni",
        )
        app.approve_advisory("TA-F002", approved_by="Vikram Kulkarni", role="agronomist", actor="Vikram Kulkarni")

        bill, _ = app.submit_fpo_bill(
            "TA-F002",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "k-unack-f002"},
            role="fpo",
            actor="Basavaraj K",
        )
        assert bill["status"] == "Products Ready"
        call = bill["simulated_call"]
        assert call is not None
        assert call["outcome"] == "Unresolved"
        assert call["informed"] is False
        assert call["acknowledged"] is False

        # Unacknowledged call notifies the assigned agronomist immediately
        notifs = app.notifications(role="agronomist", actor="Vikram Kulkarni")
        assert notifs["unread_count"] == 1
        assert notifs["items"][0]["kind"] == "bill_call_unacknowledged"
        assert notifs["items"][0]["bill_id"] == bill["bill_id"]

        # Outcomes list (Call Logs) holds full call summary while panels.js renders compact informed/acknowledged status
        rec = app.farmer("TA-F002")
        assert len(rec["outcomes"]) == 1
        assert rec["outcomes"][0]["acknowledged"] == "no"
        js_src = (HERE.parents[2] / "gate0" / "frontend" / "public" / "panels.js").read_text(encoding="utf-8")
        assert "Product details informed to farmer:" in js_src
        assert "Farmer acknowledged:" in js_src
    finally:
        app.close()


def test_12h_delivery_check_and_6h_retry_then_advisory_explanation(tmp_path):
    clk = Clock(datetime(2026, 12, 10, 9, 0, 0, tzinfo=IST))
    app = make_app(tmp_path, clock=clk, ocr_fn=lambda *_a: (True, printed_bill_ta_f001(), ""))
    srv = None
    try:
        # 1) TA-F001 bill verified & acknowledged -> arms 12h post-bill delivery check
        bill, _ = app.submit_fpo_bill(
            "TA-F001",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "k-deliv-fup-1"},
            role="fpo",
            actor="Basavaraj K",
        )
        assert bill["simulated_call"]["acknowledged"] is True
        assert bill["delivery_followup"]["status"] == "scheduled"

        # 11h 59m: must not call yet
        clk.advance(hours=11, minutes=59)
        assert app.check_delivery_followups() == []

        # 12h 00m: Attempt 1 -> NOT delivered yet -> reschedules +6h without delivering advisory usage
        clk.advance(minutes=1)
        res1 = app.check_delivery_followups(delivery_resolver=lambda *_a: False)
        assert len(res1) == 1
        assert res1[0]["delivered"] is False
        assert res1[0]["advisory_delivered"] is False
        assert res1[0]["status"] == "rescheduled"
        b_mid = app.bills.get_bill(bill["bill_id"])
        assert b_mid["delivery_followup"]["attempt_count"] == 1
        assert b_mid["delivery_followup"]["advisory_delivered"] is False

        # 5h 59m after Attempt 1 (17h 59m total): retry must not run yet
        clk.advance(hours=5, minutes=59)
        assert app.check_delivery_followups() == []

        # 6h 00m after Attempt 1 (18h 00m total): Attempt 2 -> DELIVERED -> explains product usage instructions!
        clk.advance(minutes=1)
        res2 = app.check_delivery_followups(delivery_resolver=lambda *_a: True)
        assert len(res2) == 1
        assert res2[0]["delivered"] is True
        assert res2[0]["advisory_delivered"] is True
        assert res2[0]["status"] == "completed"
        assert "Azoxystrobin 23% SC" in res2[0]["script"]
        assert "200 ml per acre in 200 litres of water" in res2[0]["script"]
        assert "Spray thoroughly on foliage and pods" in res2[0]["script"]

        b_done = app.bills.get_bill(bill["bill_id"])
        assert b_done["delivery_followup"]["status"] == "completed"
        assert b_done["delivery_followup"]["delivery_confirmed"] is True
        assert b_done["delivery_followup"]["advisory_delivered"] is True
        assert len([o for o in app.farmer("TA-F001")["outcomes"] if o["call_type"] == "fpo_delivery_advisory"]) == 2

        # Completed follow-up never fires again even on repeated checks or restart
        clk.advance(hours=12)
        assert app.check_delivery_followups() == []
        app.close()
        app = make_app(tmp_path, clock=clk, ocr_fn=lambda *_a: (True, printed_bill_ta_f001(), ""))
        assert app.check_delivery_followups() == []

        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"

        # 2) HTTP /delivery-check works on a newly submitted bill (manual demo button path)
        b_http, _ = app.submit_fpo_bill(
            "TA-F001",
            {"image_data": make_png_data_url(), "fulfilment_mode": "delivery", "delivery_date": "2026-12-12", "idempotency_key": "k-deliv-fup-2"},
            role="fpo",
            actor="Basavaraj K",
        )
        st, d1 = _http_json(
            f"{base}/api/bills/{b_http['bill_id']}/delivery-check",
            method="POST",
            headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Kavya Hegde"},
            body={"delivered": False},
        )
        assert st == 200 and d1["status"] == "rescheduled"
        st, d2 = _http_json(
            f"{base}/api/bills/{b_http['bill_id']}/delivery-check",
            method="POST",
            headers={"X-Mock-Role": "agronomist", "X-Mock-Actor": "Kavya Hegde"},
            body={"delivered": True},
        )
        assert st == 200 and d2["status"] == "completed" and d2["advisory_delivered"] is True

        # 3) Unacknowledged initial bill call (TA-F002 no_answer) must NOT arm the 12h delivery check
        app.save_advisory(
            "TA-F002",
            [{"product": "Thiamethoxam 12.6% + Lambda-cyhalothrin 9.5% ZC", "dose": "80 ml/acre", "purchase_quantity": 100, "purchase_unit": "ml", "method": "spray", "timing": "morning"}],
            role="agronomist",
            actor="Vikram Kulkarni",
        )
        app.approve_advisory("TA-F002", approved_by="Vikram Kulkarni", role="agronomist", actor="Vikram Kulkarni")
        b_unack, _ = app.submit_fpo_bill(
            "TA-F002",
            {"image_data": make_png_data_url(), "fulfilment_mode": "pickup", "idempotency_key": "k-deliv-fup-unack"},
            role="fpo",
            actor="Basavaraj K",
            **{},
        )
        # Note TA-F002's OCR text won't match TA-F001 template -> approve manually -> unacknowledged call
        b_unack = app.approve_fpo_bill(
            b_unack["bill_id"],
            {"items": [{"product": "Thiamethoxam 12.6% + Lambda-cyhalothrin 9.5% ZC", "quantity": 100, "unit": "ml"}], "total_cost": 360, "reason": ""},
            role="agronomist",
            actor="Vikram Kulkarni",
        )
        assert b_unack["simulated_call"]["acknowledged"] is False
        assert b_unack["delivery_followup"] is None
    finally:
        if srv is not None:
            srv.shutdown()
            srv.server_close()
        app.close()


def test_fpo_products_photo_verifies_without_farmer_ref_or_total_cost(tmp_path):
    clk = Clock()
    app = make_app(
        tmp_path,
        clock=clk,
        ocr_fn=lambda *_a: (True, "Item: Azoxystrobin 23% SC | Qty: 250 ml", ""),
    )
    try:
        bill, dup = app.submit_fpo_bill(
            "TA-F001",
            {
                "image_data": make_png_data_url(),
                "photo_type": "products",
                "fulfilment_mode": "pickup",
                "idempotency_key": "prod-photo-1",
            },
            role="fpo",
            actor="Basavaraj K",
        )
        assert not dup
        assert bill["photo_type"] == "products"
        assert bill["status"] == "Products Ready"
        assert bill["simulated_call"] is not None
        assert "Azoxystrobin 23% SC (250 ml)" in bill["simulated_call"]["script"]
        assert "Total cost is" not in bill["simulated_call"]["script"]
        assert bill["simulated_call"]["script"].endswith("Your products are ready for pickup at the FPO.")

        # Products photo with wrong product still escalates cleanly to agronomist and approves without mandatory total
        app2 = make_app(
            tmp_path / "wrong_prod",
            clock=clk,
            ocr_fn=lambda *_a: (True, "Item: Sulphur 80% WDG | Qty: 500 g", ""),
        )
        try:
            b_bad, _ = app2.submit_fpo_bill(
                "TA-F001",
                {
                    "image_data": make_png_data_url(),
                    "photo_type": "products",
                    "fulfilment_mode": "delivery",
                    "idempotency_key": "prod-photo-bad",
                },
                role="fpo",
                actor="Basavaraj K",
            )
            assert b_bad["photo_type"] == "products"
            assert b_bad["status"] == "Needs Agronomist Review"
            approved = app2.approve_fpo_bill(
                b_bad["bill_id"],
                {
                    "items": [{"product": "Azoxystrobin 23% SC", "quantity": 250, "unit": "ml"}],
                    "reason": "Verified replacement bottle in pack",
                },
                role="agronomist",
                actor="Kavya Hegde",
            )
            assert approved["status"] == "Products Ready"
            assert approved["simulated_call"]["script"].endswith("Your products will be delivered soon.")
        finally:
            app2.close()
    finally:
        app.close()
