"""
Automated Invoice and Transaction Report generation for AI-KrishiSeva.
Builds structured invoices for crop trade deals and equipment orders,
and generates role-scoped CSV and JSON transaction reports.
"""

import csv
from decimal import Decimal
from io import StringIO
from typing import Any, Dict, List, Tuple

from django.http import HttpResponse

from .models import EquipmentOrder, FarmerWithdrawal, Transaction, User, WalletTransaction


def get_invoice_number_for_tx(tx: Transaction) -> str:
    return f"INV-{tx.receipt_number}"


def get_invoice_number_for_equipment(order: EquipmentOrder) -> str:
    return f"INV-EQP-{order.created_at.strftime('%Y%m%d')}-{order.id:04d}"


def build_transaction_invoice_context(tx: Transaction) -> Dict[str, Any]:
    qty = float(tx.listing.quantity) or 1.0
    unit_rate = round(float(tx.amount) / qty, 2)
    return {
        "invoice_number": get_invoice_number_for_tx(tx),
        "receipt_number": tx.receipt_number,
        "tx": tx,
        "listing": tx.listing,
        "farmer": tx.farmer,
        "buyer": tx.buyer,
        "unit_rate": unit_rate,
        "platform_fee": "0.00",
        "is_verified": tx.verification_status == Transaction.VerificationStatus.VERIFIED,
    }


def build_equipment_invoice_context(order: EquipmentOrder) -> Dict[str, Any]:
    total_saved = (
        order.sponsor_discount_amount + order.member_discount_amount + order.points_discount_amount
    )
    return {
        "invoice_number": get_invoice_number_for_equipment(order),
        "order": order,
        "item": order.item,
        "customer": order.user,
        "total_saved": total_saved,
    }


def _scope_trades_queryset(user: User, status_filter: str = ""):
    qs = Transaction.objects.select_related("listing", "farmer", "buyer", "verified_by").order_by("-created_at")
    if user.role == User.Role.FARMER:
        qs = qs.filter(farmer=user)
    elif user.role == User.Role.BUYER:
        qs = qs.filter(buyer=user)
    if status_filter:
        qs = qs.filter(verification_status=status_filter)
    return qs


def generate_report_data(
    user: User,
    report_type: str = "trades",
    status_filter: str = "",
) -> Tuple[List[str], List[List[Any]], Dict[str, Any]]:
    """Generates headers, tabular rows, and summary totals for the requested report_type."""
    rtype = (report_type or "trades").strip().lower()

    if rtype == "equipment":
        qs = EquipmentOrder.objects.select_related("item", "user").order_by("-created_at")
        if user.role != User.Role.ADMIN:
            qs = qs.filter(user=user)
        headers = [
            "Invoice No",
            "Date",
            "Customer",
            "Equipment Item",
            "Sponsor",
            "Quantity",
            "MRP Total (INR)",
            "Sponsor Discount (INR)",
            "Exclusive Member Discount (INR)",
            "Points Redeemed",
            "Final Payable (INR)",
            "Status",
        ]
        rows = []
        total_paid = Decimal("0.00")
        total_saved = Decimal("0.00")
        for o in qs:
            total_paid += o.final_payable
            saved = o.sponsor_discount_amount + o.member_discount_amount + o.points_discount_amount
            total_saved += saved
            rows.append([
                get_invoice_number_for_equipment(o),
                o.created_at.strftime("%Y-%m-%d %H:%M"),
                o.user.full_name or o.user.username,
                o.item.name,
                o.item.sponsor_name,
                o.quantity,
                f"{o.original_total:.2f}",
                f"{o.sponsor_discount_amount:.2f}",
                f"{o.member_discount_amount:.2f}",
                o.points_redeemed,
                f"{o.final_payable:.2f}",
                o.status.upper(),
            ])
        return headers, rows, {
            "report_type": "equipment",
            "record_count": len(rows),
            "total_payable_inr": float(total_paid),
            "total_saved_inr": float(total_saved),
        }

    if rtype == "withdrawals":
        qs = FarmerWithdrawal.objects.select_related("farmer").order_by("-created_at")
        if user.role == User.Role.FARMER:
            qs = qs.filter(farmer=user)
        elif user.role == User.Role.BUYER:
            qs = qs.none()
        headers = [
            "Payout Reference",
            "Date",
            "Farmer",
            "Payout Method",
            "Destination",
            "IFSC",
            "Amount (INR)",
            "Status",
        ]
        rows = []
        total_amt = Decimal("0.00")
        for w in qs:
            total_amt += w.amount
            rows.append([
                w.reference_code,
                w.created_at.strftime("%Y-%m-%d %H:%M"),
                w.farmer.full_name or w.farmer.username,
                w.payout_method.upper(),
                w.destination_label,
                w.ifsc_code or "-",
                f"{w.amount:.2f}",
                w.status.upper(),
            ])
        return headers, rows, {
            "report_type": "withdrawals",
            "record_count": len(rows),
            "total_withdrawn_inr": float(total_amt),
        }

    if rtype == "wallet":
        qs = WalletTransaction.objects.select_related("wallet__buyer").order_by("-created_at")
        if user.role == User.Role.BUYER:
            qs = qs.filter(wallet__buyer=user)
        elif user.role == User.Role.FARMER:
            qs = qs.none()
        headers = [
            "Reference Code",
            "Date",
            "Buyer",
            "Transaction Type",
            "Amount (INR)",
            "Description",
            "Status",
        ]
        rows = []
        total_topup = Decimal("0.00")
        total_debit = Decimal("0.00")
        for wt in qs:
            if wt.tx_type in (WalletTransaction.TxType.TOPUP, WalletTransaction.TxType.REFUND):
                total_topup += wt.amount
            else:
                total_debit += wt.amount
            rows.append([
                wt.reference_code,
                wt.created_at.strftime("%Y-%m-%d %H:%M"),
                wt.wallet.buyer.full_name or wt.wallet.buyer.username,
                wt.tx_type.upper(),
                f"{wt.amount:.2f}",
                wt.description,
                wt.status.upper(),
            ])
        return headers, rows, {
            "report_type": "wallet",
            "record_count": len(rows),
            "total_credits_inr": float(total_topup),
            "total_debits_inr": float(total_debit),
        }

    # Default: Crop Trade Transactions ("trades")
    qs = _scope_trades_queryset(user, status_filter)
    headers = [
        "Invoice No",
        "Receipt No",
        "Created At",
        "Crop",
        "Quantity",
        "Unit",
        "Grade",
        "Farmer",
        "Buyer",
        "Amount (INR)",
        "Payment Method",
        "UTR Number",
        "Verification Status",
        "Verified At",
    ]
    rows = []
    total_vol = Decimal("0.00")
    verified_vol = Decimal("0.00")
    verified_count = 0
    pending_count = 0
    for tx in qs:
        total_vol += tx.amount
        if tx.verification_status == Transaction.VerificationStatus.VERIFIED:
            verified_vol += tx.amount
            verified_count += 1
        elif tx.verification_status in (
            Transaction.VerificationStatus.AWAITING_PROOF,
            Transaction.VerificationStatus.PROOF_SUBMITTED,
        ):
            pending_count += 1
        rows.append([
            get_invoice_number_for_tx(tx),
            tx.receipt_number,
            tx.created_at.strftime("%Y-%m-%d %H:%M"),
            tx.listing.crop_name,
            f"{tx.listing.quantity}",
            tx.listing.unit,
            tx.listing.quality_grade,
            tx.farmer.full_name or tx.farmer.username,
            tx.buyer.business_name or tx.buyer.full_name or tx.buyer.username,
            f"{tx.amount:.2f}",
            tx.payment_method.upper(),
            tx.utr_number or "-",
            tx.verification_status.upper(),
            tx.verified_at.strftime("%Y-%m-%d %H:%M") if tx.verified_at else "-",
        ])
    return headers, rows, {
        "report_type": "trades",
        "record_count": len(rows),
        "verified_count": verified_count,
        "pending_count": pending_count,
        "total_volume_inr": float(total_vol),
        "verified_volume_inr": float(verified_vol),
    }


def render_csv_response(filename: str, headers: List[str], rows: List[List[Any]]) -> HttpResponse:
    buf = StringIO()
    # UTF-8 BOM makes Excel display INR & Unicode names properly
    buf.write("\ufeff")
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    response = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
