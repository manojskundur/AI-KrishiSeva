"""
Comprehensive integration & unit test suite for AgriConnect AI.
Verifies Aadhaar KYC auth, role-separated portals, live bidding,
post-bid Payment Screenshot + UTR verification, wallet, rewards,
equipment discounts, ML forecasting, and multilingual AI.
"""

from io import BytesIO
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from PIL import Image

from core.models import CropListing, EquipmentItem, MarketPriceRecord, Transaction, User


def _make_test_image(name="proof.png") -> SimpleUploadedFile:
    buf = BytesIO()
    img = Image.new("RGB", (120, 80), color=(34, 197, 94))
    img.save(buf, format="PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class AgriConnectEndToEndTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username="admin_test",
            password="StrongAdminPassword1!",
            role=User.Role.ADMIN,
            full_name="Test Admin",
        )
        self.equip = EquipmentItem.objects.create(
            name="Hybrid Seeds",
            category=EquipmentItem.Category.SEEDS,
            price=1000,
            sponsor_name="SeedCo",
            sponsor_discount_pct=20,
            max_points_redeemable=150,
            stock=10,
        )
        MarketPriceRecord.objects.create(
            crop_name="Tomato",
            mandi_name="Shivamogga APMC",
            state="Karnataka",
            min_price=2100,
            max_price=2500,
            modal_price=2350,
            price_date="2026-11-25",
        )

    def _register_otp_user(self, client: Client, role: str, mobile: str, aadhaar: str, full_name: str):
        req_resp = client.post(
            "/api/auth/request-otp/",
            data={
                "role": role,
                "mode": "register",
                "mobile": mobile,
                "aadhaar_number": aadhaar,
            },
            content_type="application/json",
        )
        self.assertEqual(req_resp.status_code, 200, req_resp.content)
        otp = req_resp.json()["sandbox_otp"]
        ver_resp = client.post(
            "/api/auth/verify-otp/",
            data={
                "role": role,
                "mode": "register",
                "mobile": mobile,
                "aadhaar_number": aadhaar,
                "otp": otp,
                "full_name": full_name,
                "location": "Shivamogga",
            },
            content_type="application/json",
        )
        self.assertEqual(ver_resp.status_code, 201, ver_resp.content)
        return ver_resp.json()

    def test_aadhaar_validation_and_role_isolation(self):
        c = Client()
        # Rejects invalid Aadhaar (too short / repeated digits / starts with 1)
        for bad_aadhaar in ("12345", "222222222222", "123456789012"):
            r = c.post(
                "/api/auth/request-otp/",
                data={"role": "farmer", "mode": "register", "mobile": "9876543299", "aadhaar_number": bad_aadhaar},
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 400)

        # Separate pages render properly
        self.assertEqual(c.get("/login/farmer/").status_code, 200)
        self.assertEqual(c.get("/login/buyer/").status_code, 200)
        self.assertEqual(c.get("/login/admin/").status_code, 200)

        # Register farmer -> cannot access buyer or admin dashboards
        self._register_otp_user(c, "farmer", "9876543211", "234567890123", "Kisan Test")
        self.assertEqual(c.get("/farmer/dashboard/").status_code, 200)
        self.assertEqual(c.get("/buyer/dashboard/").status_code, 302)
        self.assertEqual(c.get("/admin/dashboard/").status_code, 302)

    def test_full_judge_demo_flow_with_utr_and_screenshot(self):
        farmer_c = Client()
        buyer1_c = Client()
        buyer2_c = Client()
        admin_c = Client()

        # 1. Free Farmer Registration (+100 pts)
        f_auth = self._register_otp_user(farmer_c, "farmer", "9876540001", "234567890123", "Ramesh Farmer")
        self.assertEqual(f_auth["user"]["reward_points"], 100)
        self.assertEqual(f_auth["user"]["masked_aadhaar"], "XXXX-XXXX-0123")

        # 2. Farmer lists Tomato (+25 pts)
        listing_resp = farmer_c.post(
            "/api/listings/",
            data={
                "crop_name": "Tomato",
                "category": "Vegetables",
                "quantity": "10",
                "unit": "Quintal",
                "quality_grade": "A",
                "min_price": "20000",
                "location": "Shivamogga",
                "photo": _make_test_image("tomato.png"),
            },
        )
        self.assertEqual(listing_resp.status_code, 201, listing_resp.content)
        listing_id = listing_resp.json()["listing"]["id"]
        self.assertEqual(listing_resp.json()["points_awarded"], 25)

        # 3. Two Buyers register with Aadhaar + OTP & place competing bids
        self._register_otp_user(buyer1_c, "buyer", "9845000001", "345678901234", "Buyer One")
        self._register_otp_user(buyer2_c, "buyer", "9845000002", "456789012345", "Buyer Two")

        b1 = buyer1_c.post(f"/api/listings/{listing_id}/bid/", data={"amount": 21000}, content_type="application/json")
        self.assertEqual(b1.status_code, 201)

        # Lower bid must fail
        low = buyer2_c.post(f"/api/listings/{listing_id}/bid/", data={"amount": 20500}, content_type="application/json")
        self.assertEqual(low.status_code, 400)

        # Higher bid succeeds
        b2 = buyer2_c.post(f"/api/listings/{listing_id}/bid/", data={"amount": 23500}, content_type="application/json")
        self.assertEqual(b2.status_code, 201)
        winning_bid_id = b2.json()["bid"]["id"]

        # 4. Farmer accepts best bid -> creates Transaction awaiting_proof
        acc = farmer_c.post(f"/api/bids/{winning_bid_id}/accept/")
        self.assertEqual(acc.status_code, 200, acc.content)
        tx_id = acc.json()["transaction"]["id"]
        self.assertEqual(acc.json()["transaction"]["verification_status"], "awaiting_proof")

        # 5. Winning Buyer submits Payment Screenshot + UTR number
        # Missing screenshot fails
        bad_proof = buyer2_c.post(
            f"/api/transactions/{tx_id}/submit-proof/",
            data={"utr_number": "UTR20261130001", "payment_method": "upi"},
        )
        self.assertEqual(bad_proof.status_code, 400)

        good_proof = buyer2_c.post(
            f"/api/transactions/{tx_id}/submit-proof/",
            data={
                "utr_number": "UTR20261130001",
                "payment_method": "upi",
                "payment_screenshot": _make_test_image("upi_receipt.png"),
            },
        )
        self.assertEqual(good_proof.status_code, 200, good_proof.content)
        self.assertEqual(good_proof.json()["transaction"]["verification_status"], "proof_submitted")
        self.assertEqual(good_proof.json()["transaction"]["utr_number"], "UTR20261130001")

        # 6. Admin logs in via separate Admin endpoint & verifies UTR + Screenshot
        adm_login = admin_c.post(
            "/api/auth/admin-login/",
            data={"username": "admin_test", "password": "StrongAdminPassword1!"},
            content_type="application/json",
        )
        self.assertEqual(adm_login.status_code, 200)

        verify_resp = admin_c.post(
            f"/api/transactions/{tx_id}/verify/",
            data={"decision": "verify", "notes": "UTR matched"},
            content_type="application/json",
        )
        self.assertEqual(verify_resp.status_code, 200, verify_resp.content)
        self.assertEqual(verify_resp.json()["transaction"]["verification_status"], "verified")

        # Check Farmer loyalty points: 100 (reg) + 25 (listing) + 150 (sale) = 275
        rew_resp = farmer_c.get("/api/rewards/")
        self.assertEqual(rew_resp.json()["balance"], 275)

        # 6b. Farmer Earnings & Withdraw Amount
        earn_resp = farmer_c.get("/api/farmer/earnings/")
        self.assertEqual(earn_resp.status_code, 200)
        self.assertEqual(earn_resp.json()["available_balance"], 23500.0)

        # Cannot withdraw more than available earnings
        over_wd = farmer_c.post(
            "/api/farmer/withdraw/",
            data={"amount": 30000, "payout_method": "upi", "upi_id": "ramesh@upi"},
            content_type="application/json",
        )
        self.assertEqual(over_wd.status_code, 400)

        # Valid UPI withdrawal succeeds
        wd1 = farmer_c.post(
            "/api/farmer/withdraw/",
            data={"amount": 10000, "payout_method": "upi", "upi_id": "ramesh@upi"},
            content_type="application/json",
        )
        self.assertEqual(wd1.status_code, 201, wd1.content)
        self.assertEqual(wd1.json()["available_balance"], 13500.0)

        # Valid Bank Transfer withdrawal masks account number
        wd2 = farmer_c.post(
            "/api/farmer/withdraw/",
            data={
                "amount": 3500,
                "payout_method": "bank_transfer",
                "account_holder": "Ramesh Farmer",
                "account_number": "123456789012",
                "ifsc_code": "SBIN0001234",
            },
            content_type="application/json",
        )
        self.assertEqual(wd2.status_code, 201, wd2.content)
        self.assertEqual(wd2.json()["available_balance"], 10000.0)
        self.assertEqual(wd2.json()["withdrawal"]["destination_label"], "Bank A/C XXXX9012")

        # 7. Farmer redeems points in Equipment Marketplace with sponsor + exclusive member discounts
        eq_resp = farmer_c.post(
            "/api/equipment/order/",
            data={"item_id": self.equip.id, "quantity": 1, "points_to_redeem": 150},
            content_type="application/json",
        )
        self.assertEqual(eq_resp.status_code, 201, eq_resp.content)
        # Price 1000 - 20% sponsor (200) - 150 pts = 650
        self.assertEqual(eq_resp.json()["order"]["final_payable"], 650.0)
        self.assertEqual(eq_resp.json()["order"]["remaining_points"], 125)

        # Admin adds exclusive 10% member discount -> combined 30% off + filtering works
        upd_eq = admin_c.patch(
            f"/api/equipment/{self.equip.id}/",
            data={"member_discount_pct": 10, "stock": 20},
            content_type="application/json",
        )
        self.assertEqual(upd_eq.status_code, 200)
        eq_list = farmer_c.get("/api/equipment/?category=seeds&q=Hybrid").json()["items"]
        self.assertEqual(eq_list[0]["total_exclusive_discount_pct"], 30)
        self.assertEqual(eq_list[0]["discounted_price"], 700.0)
        eq_orders = farmer_c.get("/api/equipment/orders/").json()["orders"]
        self.assertEqual(len(eq_orders), 1)

        # 8. Buyer demos Prepaid Wallet top-up
        topup_resp = buyer1_c.post(
            "/api/wallet/topup/",
            data={"amount": 10000},
            content_type="application/json",
        )
        self.assertEqual(topup_resp.status_code, 201)
        self.assertEqual(topup_resp.json()["balance"], 10000.0)

        # 9. Market Intelligence ML (Price + Demand Forecasting + Recommendations) & Multilingual AI
        intel = farmer_c.get("/api/market/intelligence/?crop=Tomato&grade=A")
        self.assertEqual(intel.status_code, 200)
        intel_data = intel.json()
        self.assertGreater(intel_data["predicted_modal_price"], 0)
        self.assertIn("demand_score", intel_data["demand_forecast"])
        self.assertGreater(intel_data["demand_forecast"]["forecasted_7d_demand_tonnes"], 0)
        self.assertEqual(len(intel_data["forward_outlook"]), 3)
        self.assertTrue(len(intel_data["recommendations"]["timing_action"]) > 5)
        self.assertGreater(len(intel_data["recommendations"]["top_demand_crops"]), 0)

        for lang in ("en", "hi", "kn"):
            df_chat = farmer_c.post(
                "/api/ai/chat/",
                data={"message": "What is Tomato demand forecast?", "language": lang},
                content_type="application/json",
            )
            self.assertEqual(df_chat.status_code, 200)
            self.assertEqual(df_chat.json()["intent"], "demand_forecast")

        langs = farmer_c.get("/api/ai/languages/")
        self.assertEqual(langs.json()["total_languages"], 23)  # 22 Scheduled Indian Languages + English

        for lang in ("en", "hi", "kn"):
            chat = farmer_c.post(
                "/api/ai/chat/",
                data={"message": "What is Tomato price?", "language": lang},
                content_type="application/json",
            )
            self.assertEqual(chat.status_code, 200)
            self.assertTrue(len(chat.json()["reply"]) > 10)

            summary = farmer_c.post(
                "/api/ai/chat/",
                data={"message": "", "language": lang, "action": "dashboard_summary"},
                content_type="application/json",
            )
            self.assertEqual(summary.status_code, 200)
            self.assertEqual(summary.json()["intent"], "dashboard_summary")
            self.assertIn("10000", summary.json()["reply"])

        # 10. Voice-first crop form auto-fill (EN/HI/KN) & voice tab navigation
        v_en = farmer_c.post(
            "/api/ai/chat/",
            data={"message": "Sell 10 quintal tomato for 22000", "language": "en"},
            content_type="application/json",
        )
        self.assertEqual(v_en.status_code, 200)
        self.assertEqual(v_en.json()["ui_action"]["type"], "fill_listing")
        self.assertEqual(v_en.json()["ui_action"]["fields"]["crop_name"], "Tomato")
        self.assertEqual(v_en.json()["ui_action"]["fields"]["quantity"], 10.0)
        self.assertEqual(v_en.json()["ui_action"]["fields"]["min_price"], 22000.0)

        v_hi = farmer_c.post(
            "/api/ai/chat/",
            data={"message": "10 क्विंटल प्याज 28000 में बेचो", "language": "hi"},
            content_type="application/json",
        )
        self.assertEqual(v_hi.json()["ui_action"]["fields"]["crop_name"], "Onion")

        v_kn = farmer_c.post(
            "/api/ai/chat/",
            data={"message": "5 ಕ್ವಿಂಟಾಲ್ ಟೊಮೆಟೊ 12000 ರೂಪಾಯಿಗೆ ಮಾರಾಟ", "language": "kn"},
            content_type="application/json",
        )
        self.assertEqual(v_kn.json()["ui_action"]["fields"]["crop_name"], "Tomato")

        v_earn = farmer_c.post(
            "/api/ai/chat/",
            data={"message": "Check my earnings", "language": "en"},
            content_type="application/json",
        )
        self.assertEqual(v_earn.json()["ui_action"]["tab"], "tabSales")

        # 11. Automated Invoice & Transaction Report Generation (HTML/PDF + JSON + CSV)
        inv_tx_farmer = farmer_c.get(f"/invoices/transaction/{tx_id}/")
        self.assertEqual(inv_tx_farmer.status_code, 200)
        self.assertIn(b"INV-", inv_tx_farmer.content)
        self.assertIn(b"UTR20261130001", inv_tx_farmer.content)

        # Unrelated buyer1 cannot view buyer2's deal invoice
        self.assertEqual(buyer1_c.get(f"/invoices/transaction/{tx_id}/").status_code, 403)
        self.assertEqual(admin_c.get(f"/invoices/transaction/{tx_id}/").status_code, 200)

        eq_order_id = eq_resp.json()["order"]["id"]
        inv_eq = farmer_c.get(f"/invoices/equipment/{eq_order_id}/")
        self.assertEqual(inv_eq.status_code, 200)
        self.assertIn(b"INV-EQP-", inv_eq.content)

        rep_json = admin_c.get("/api/reports/transactions/?report_type=trades&format=json")
        self.assertEqual(rep_json.status_code, 200)
        self.assertEqual(rep_json.json()["summary"]["verified_count"], 1)
        self.assertEqual(rep_json.json()["summary"]["verified_volume_inr"], 23500.0)

        for rtype in ("trades", "equipment", "withdrawals", "wallet"):
            csv_resp = admin_c.get(f"/api/reports/transactions/?report_type={rtype}&format=csv")
            self.assertEqual(csv_resp.status_code, 200)
            self.assertIn("text/csv", csv_resp["Content-Type"])
            self.assertIn(f"ai_krishiseva_{rtype}_report.csv", csv_resp["Content-Disposition"])
