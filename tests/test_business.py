import unittest
from decimal import Decimal
from pathlib import Path
import re
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
from fastapi.testclient import TestClient


class BusinessFlowTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        main.Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.session_patch = patch.object(main, "SessionLocal", self.factory)
        self.session_patch.start()
        with self.factory() as db:
            shop = main.Shop(name="Test Shop", owner_wa_id="923001234567", language="English")
            db.add(shop)
            db.flush()
            product = main.Product(shop_id=shop.id, name="Sugar", aliases_json='["cheeni"]', unit="kg",
                                   stock=Decimal("20"), sale_price=Decimal("180"), purchase_price=Decimal("150"))
            db.add(product)
            db.commit()
            self.shop_id = shop.id
            self.product_id = product.id

    def tearDown(self):
        self.session_patch.stop()
        main.Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def action(self, intent, **overrides):
        result = {"intent": intent, "language": "English", "item": None, "unit": None, "quantity": None,
                  "unit_price_pkr": None, "total_pkr": None, "description": None, "counterparty": None,
                  "credit": False, "question": "Please clarify."}
        result.update(overrides)
        return result

    def snapshot(self):
        with self.factory() as db:
            product = db.get(main.Product, self.product_id)
            entries = list(db.scalars(select(main.Entry).where(main.Entry.shop_id == self.shop_id)))
            return Decimal(product.stock), entries

    def test_sale_uses_catalog_price_and_reduces_stock(self):
        parsed = self.action("sale", item="Sugar", unit="kg", quantity=10)
        with patch.object(main, "parse_action", return_value=parsed):
            reply, language, clarification = main.handle_business_request(self.shop_id, "msg-sale-1", "sold 10 kg sugar")
        stock, entries = self.snapshot()
        self.assertEqual(stock, Decimal("10.000"))
        self.assertEqual(entries[0].amount, Decimal("1800.00"))
        self.assertIn("PKR 1,800.00", reply)
        self.assertEqual(language, "English")
        self.assertFalse(clarification)

    def test_oversell_changes_neither_stock_nor_ledger(self):
        parsed = self.action("sale", item="Sugar", unit="kg", quantity=25, unit_price_pkr=180)
        with patch.object(main, "parse_action", return_value=parsed):
            reply, _, clarification = main.handle_business_request(self.shop_id, "msg-sale-2", "sold 25 kg sugar")
        stock, entries = self.snapshot()
        self.assertEqual(stock, Decimal("20.000"))
        self.assertEqual(entries, [])
        self.assertIn("Nothing was changed", reply)
        self.assertFalse(clarification)

    def test_purchase_increases_stock_and_records_cost(self):
        parsed = self.action("purchase", item="Sugar", unit="kg", quantity=5, unit_price_pkr=150)
        with patch.object(main, "parse_action", return_value=parsed):
            main.handle_business_request(self.shop_id, "msg-purchase-1", "bought 5 kg sugar")
        stock, entries = self.snapshot()
        self.assertEqual(stock, Decimal("25.000"))
        self.assertEqual(entries[0].amount, Decimal("750.00"))

    def test_credit_sale_and_customer_payment_update_balance(self):
        credit = self.action("sale", item="Sugar", unit="kg", quantity=2, counterparty="Ahmed", credit=True)
        payment = self.action("customer_payment", total_pkr=200, counterparty="Ahmed")
        with patch.object(main, "parse_action", return_value=credit):
            main.handle_business_request(self.shop_id, "msg-credit-1", "sold sugar on credit to Ahmed")
        with patch.object(main, "parse_action", return_value=payment):
            reply, _, _ = main.handle_business_request(self.shop_id, "msg-payment-1", "Ahmed paid 200")
        with self.factory() as db:
            rows = list(db.scalars(select(main.Entry).where(main.Entry.shop_id == self.shop_id)))
        self.assertEqual(len(rows), 2)
        self.assertEqual(sum((Decimal(row.balance_delta) for row in rows), Decimal("0")), Decimal("160.00"))
        self.assertIn("Remaining balance: PKR 160.00", reply)

    def test_overpayment_is_refused(self):
        credit = self.action("sale", item="Sugar", unit="kg", quantity=1, counterparty="Ahmed", credit=True)
        payment = self.action("customer_payment", total_pkr=500, counterparty="Ahmed")
        with patch.object(main, "parse_action", return_value=credit):
            main.handle_business_request(self.shop_id, "msg-credit-2", "one sugar on credit")
        with patch.object(main, "parse_action", return_value=payment):
            reply, _, _ = main.handle_business_request(self.shop_id, "msg-payment-2", "Ahmed paid 500")
        _, entries = self.snapshot()
        self.assertEqual(len(entries), 1)
        self.assertIn("Nothing was changed", reply)

    def test_missing_details_create_a_pending_clarification(self):
        parsed = self.action("sale", item="Sugar", unit="kg", quantity=None)
        with patch.object(main, "parse_action", return_value=parsed):
            reply, _, clarification = main.handle_business_request(self.shop_id, "msg-clarify-1", "sell some sugar")
        with self.factory() as db:
            pending = db.scalar(select(main.Pending).where(main.Pending.shop_id == self.shop_id))
        self.assertTrue(clarification)
        self.assertEqual(reply, "Please clarify.")
        self.assertIsNotNone(pending)

    def test_duplicate_message_id_is_idempotent(self):
        parsed = self.action("sale", item="Sugar", unit="kg", quantity=3)
        with patch.object(main, "parse_action", return_value=parsed) as parser:
            main.handle_business_request(self.shop_id, "same-wa-id", "sold three sugar")
            reply, _, _ = main.handle_business_request(self.shop_id, "same-wa-id", "sold three sugar")
        stock, entries = self.snapshot()
        self.assertEqual(stock, Decimal("17.000"))
        self.assertEqual(len(entries), 1)
        self.assertIn("already recorded", reply)
        parser.assert_called_once()

    def test_summary_api_returns_dashboard_metrics(self):
        parsed = self.action("sale", item="Sugar", unit="kg", quantity=2)
        with patch.object(main, "parse_action", return_value=parsed):
            main.handle_business_request(self.shop_id, "msg-summary-1", "sold 2 kg sugar")
        with self.factory() as db:
            summary = main.shop_summary(self.shop_id, db)
        self.assertEqual(summary["metrics"]["product_count"], 1)
        self.assertEqual(Decimal(summary["metrics"]["sales_today_pkr"]), Decimal("360.00"))
        self.assertEqual(len(summary["sales_trend"]), 7)
        self.assertEqual(len(summary["recent_entries"]), 1)

    def test_frontend_and_assets_are_served(self):
        with TestClient(main.app) as client:
            page = client.get("/")
            css = client.get("/assets/styles.css")
            js = client.get("/assets/app.js")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Dukaan — Business, in your voice", page.text)
        self.assertEqual(css.status_code, 200)
        self.assertIn(".sidebar", css.text)
        self.assertEqual(js.status_code, 200)
        self.assertIn("renderOverview", js.text)

    def test_frontend_references_existing_elements_and_has_mobile_layout(self):
        root = Path(__file__).resolve().parents[1] / "frontend"
        html = (root / "index.html").read_text(encoding="utf-8")
        js = (root / "assets" / "app.js").read_text(encoding="utf-8")
        css = (root / "assets" / "styles.css").read_text(encoding="utf-8")
        ids = set(re.findall(r'\bid="([^"]+)"', html))
        referenced = set(re.findall(r"\$\(['\"]#([\w-]+)['\"]", js))
        self.assertFalse(referenced - ids, f"Missing frontend elements: {sorted(referenced - ids)}")
        self.assertIn("@media(max-width:620px)", css)
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn("role=\"status\"", html)

    def test_protected_summary_endpoint_returns_dashboard_data(self):
        with patch.object(main.settings, "admin_token", "test-admin-key"):
            with TestClient(main.app) as client:
                denied = client.get(f"/admin/shops/{self.shop_id}/summary")
                allowed = client.get(f"/admin/shops/{self.shop_id}/summary", headers={"X-Admin-Token": "test-admin-key"})
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.json()["shop"]["name"], "Test Shop")

    def test_voice_reverse_last_restores_stock_and_balance(self):
        credit = self.action("sale", item="Sugar", unit="kg", quantity=4, counterparty="Bilal", credit=True)
        undo = self.action("reverse_last")
        with patch.object(main, "parse_action", return_value=credit):
            main.handle_business_request(self.shop_id, "msg-rev-1", "sold 4 kg sugar on credit to Bilal")
        with patch.object(main, "parse_action", return_value=undo):
            reply, _, clarification = main.handle_business_request(self.shop_id, "msg-rev-2", "undo last transaction")
        stock, entries = self.snapshot()
        self.assertFalse(clarification)
        self.assertIn("Reversed last transaction", reply)
        self.assertEqual(stock, Decimal("20.000"))
        self.assertEqual(len(entries), 2)
        with self.factory() as db:
            self.assertEqual(main.account_balances(db, self.shop_id), [])
            summary = main.shop_summary(self.shop_id, db)
            self.assertEqual(Decimal(summary["metrics"]["sales_today_pkr"]), Decimal("0.00"))

    def test_admin_reverse_entry_endpoint_and_double_reverse_guard(self):
        parsed = self.action("sale", item="Sugar", unit="kg", quantity=5)
        with patch.object(main, "parse_action", return_value=parsed):
            main.handle_business_request(self.shop_id, "msg-admin-rev-1", "sold 5 kg sugar")
        _, entries = self.snapshot()
        entry_id = entries[0].id
        with patch.object(main.settings, "admin_token", "test-admin-key"):
            with TestClient(main.app) as client:
                first = client.post(
                    f"/admin/shops/{self.shop_id}/entries/{entry_id}/reverse",
                    json={"reason": "wrong item"},
                    headers={"X-Admin-Token": "test-admin-key"},
                )
                second = client.post(
                    f"/admin/shops/{self.shop_id}/entries/{entry_id}/reverse",
                    headers={"X-Admin-Token": "test-admin-key"},
                )
                listed = client.get(
                    f"/admin/shops/{self.shop_id}/entries",
                    headers={"X-Admin-Token": "test-admin-key"},
                )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["kind"], "reversal")
        self.assertEqual(second.status_code, 409)
        orig = next(item for item in listed.json() if item["id"] == entry_id)
        self.assertTrue(orig["is_reversed"])

    def test_durable_job_queue_enqueues_and_retries(self):
        msg = {"id": "wa-job-1", "from": "923001234567", "type": "text", "text": {"body": "hello"}}
        self.assertTrue(main.enqueue_inbound_message(msg))
        self.assertFalse(main.enqueue_inbound_message(msg))
        with patch.object(main, "handle_message", side_effect=RuntimeError("boom")):
            for _ in range(main.MAX_JOB_ATTEMPTS):
                main.process_pending_jobs()
        with self.factory() as db:
            job = db.scalar(select(main.InboundJob).where(main.InboundJob.message_id == "wa-job-1"))
            self.assertEqual(job.status, "failed")
            self.assertEqual(job.attempts, main.MAX_JOB_ATTEMPTS)
            self.assertIn("boom", job.last_error)

    def test_health_and_admin_metrics_endpoints(self):
        with patch.object(main.settings, "admin_token", "test-admin-key"):
            with TestClient(main.app) as client:
                health_resp = client.get("/health")
                denied = client.get("/admin/metrics")
                metrics_resp = client.get("/admin/metrics", headers={"X-Admin-Token": "test-admin-key"})
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(health_resp.json()["database"], "ok")
        self.assertIn("queue", health_resp.json())
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(metrics_resp.status_code, 200)
        self.assertEqual(metrics_resp.json()["shops"], 1)

    def test_migrations_upgrade_legacy_entries_table(self):
        from sqlalchemy import inspect, text
        import migrations

        legacy_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        with legacy_engine.begin() as conn:
            conn.execute(text("CREATE TABLE shops (id INTEGER PRIMARY KEY, name VARCHAR(120), owner_wa_id VARCHAR(40), language VARCHAR(40))"))
            conn.execute(text("CREATE TABLE entries (id INTEGER PRIMARY KEY, shop_id INTEGER, message_id VARCHAR(160), kind VARCHAR(30))"))
        applied = migrations.run_migrations(legacy_engine, main.Base.metadata)
        self.assertEqual(applied, ["0001_initial", "0002_reversals_and_durable_jobs"])
        inspector = inspect(legacy_engine)
        entry_cols = {c["name"] for c in inspector.get_columns("entries")}
        self.assertIn("reversed_entry_id", entry_cols)
        self.assertIn("inbound_jobs", inspector.get_table_names())
        self.assertTrue(all(item["applied"] for item in migrations.migration_status(legacy_engine)))
        legacy_engine.dispose()

    def test_language_quality_gate_evaluates_all_languages(self):
        from evals.quality_gate import QUALITY_CASES, evaluate_cases

        lookup = {c.transcript: {
            "intent": c.expected_intent,
            "item": c.expected_item,
            "quantity": c.expected_quantity,
            "unit": c.expected_unit,
            "total_pkr": c.expected_total_pkr,
            "credit": c.expected_credit,
            "counterparty": c.expected_counterparty,
        } for c in QUALITY_CASES}
        report = evaluate_cases(lambda transcript, _: lookup[transcript])
        self.assertTrue(report["passed"])
        self.assertEqual(report["overall_accuracy"], 1.0)
        self.assertEqual(report["total"], len(QUALITY_CASES))


if __name__ == "__main__":
    unittest.main()
