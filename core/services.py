"""
Core transactional business logic for AgriConnect AI:
- Loyalty reward points (strictly non-cash, non-loan)
- Real-time bidding & acceptance
- Buyer payment proof (UTR + Screenshot) submission & Admin verification
- Buyer prepaid wallet top-up, debit, and refund
- Equipment marketplace purchase with sponsor discount & points redemption
"""

import re
import uuid
from decimal import Decimal
from typing import Optional

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from PIL import Image

from .models import (
    Bid,
    CropListing,
    EquipmentItem,
    EquipmentOrder,
    FarmerWithdrawal,
    RewardPointLedger,
    Transaction,
    User,
    Wallet,
    WalletTransaction,
)
from .realtime import event_bus
from .security import validate_utr_number


def award_points(user: User, points: int, reason: str, reference_code: str = "") -> RewardPointLedger:
    """Credits or debits non-cash loyalty points."""
    return RewardPointLedger.objects.create(
        user=user,
        points_delta=points,
        reason=reason,
        reference_code=reference_code,
    )


def get_or_create_wallet(buyer: User) -> Wallet:
    wallet, _ = Wallet.objects.get_or_create(buyer=buyer)
    return wallet


def serialize_listing(listing: CropListing) -> dict:
    highest = listing.bids.filter(status__in=[Bid.Status.ACTIVE, Bid.Status.ACCEPTED]).order_by("-amount").first()
    tx = getattr(listing, "transaction", None)
    return {
        "id": listing.id,
        "farmer_id": listing.farmer_id,
        "farmer_name": listing.farmer.full_name or listing.farmer.username,
        "farmer_location": listing.farmer.location,
        "crop_name": listing.crop_name,
        "category": listing.category,
        "quantity": float(listing.quantity),
        "unit": listing.unit,
        "quality_grade": listing.quality_grade,
        "min_price": float(listing.min_price),
        "current_highest_bid": float(listing.current_highest_bid),
        "location": listing.location,
        "harvest_date": listing.harvest_date.isoformat() if listing.harvest_date else None,
        "description": listing.description,
        "photo_url": listing.photo.url if listing.photo else "",
        "status": listing.status,
        "bid_count": listing.bids.count(),
        "highest_bidder_name": (highest.buyer.business_name or highest.buyer.full_name) if highest else None,
        "transaction_id": tx.id if tx else None,
        "created_at": listing.created_at.isoformat(),
    }


def serialize_bid(bid: Bid) -> dict:
    return {
        "id": bid.id,
        "listing_id": bid.listing_id,
        "crop_name": bid.listing.crop_name,
        "buyer_id": bid.buyer_id,
        "buyer_name": bid.buyer.business_name or bid.buyer.full_name or bid.buyer.username,
        "buyer_verified": bid.buyer.aadhaar_verified,
        "amount": float(bid.amount),
        "status": bid.status,
        "note": bid.note,
        "created_at": bid.created_at.isoformat(),
    }


def serialize_transaction(tx: Transaction) -> dict:
    return {
        "id": tx.id,
        "invoice_number": f"INV-{tx.receipt_number}",
        "invoice_url": f"/invoices/transaction/{tx.id}/",
        "receipt_number": tx.receipt_number,
        "listing_id": tx.listing_id,
        "crop_name": tx.listing.crop_name,
        "quantity": float(tx.listing.quantity),
        "unit": tx.listing.unit,
        "quality_grade": tx.listing.quality_grade,
        "bid_id": tx.bid_id,
        "farmer_id": tx.farmer_id,
        "farmer_name": tx.farmer.full_name or tx.farmer.username,
        "farmer_mobile": tx.farmer.mobile,
        "buyer_id": tx.buyer_id,
        "buyer_name": tx.buyer.business_name or tx.buyer.full_name or tx.buyer.username,
        "buyer_mobile": tx.buyer.mobile,
        "amount": float(tx.amount),
        "payment_method": tx.payment_method,
        "utr_number": tx.utr_number or "",
        "payment_screenshot_url": tx.payment_screenshot.url if tx.payment_screenshot else "",
        "verification_status": tx.verification_status,
        "admin_notes": tx.admin_notes,
        "proof_submitted_at": tx.proof_submitted_at.isoformat() if tx.proof_submitted_at else None,
        "verified_at": tx.verified_at.isoformat() if tx.verified_at else None,
        "created_at": tx.created_at.isoformat(),
    }


@transaction.atomic
def place_live_bid(listing_id: int, buyer: User, amount: Decimal, note: str = "") -> Bid:
    listing = CropListing.objects.select_for_update().get(id=listing_id)
    if listing.status != CropListing.Status.OPEN:
        raise ValueError("Bidding is closed for this crop listing.")
    if amount < listing.min_price:
        raise ValueError(f"Bid must be at least the minimum reserve price of INR {listing.min_price}.")
    if amount <= listing.current_highest_bid:
        raise ValueError(f"Bid must exceed the current highest bid of INR {listing.current_highest_bid}.")

    # Mark previous active bids as outbid
    listing.bids.filter(status=Bid.Status.ACTIVE).update(status=Bid.Status.OUTBID)

    bid = Bid.objects.create(
        listing=listing,
        buyer=buyer,
        amount=amount,
        status=Bid.Status.ACTIVE,
        note=note[:200],
    )
    listing.current_highest_bid = amount
    listing.save(update_fields=["current_highest_bid", "updated_at"])

    payload = {
        "listing_id": listing.id,
        "crop_name": listing.crop_name,
        "current_highest_bid": float(amount),
        "bid": serialize_bid(bid),
    }
    event_bus.publish("bid_placed", payload)
    return bid


@transaction.atomic
def accept_bid(bid_id: int, farmer: User) -> Transaction:
    bid = Bid.objects.select_for_update().select_related("listing", "buyer").get(id=bid_id)
    listing = CropListing.objects.select_for_update().get(id=bid.listing_id)

    if listing.farmer_id != farmer.id:
        raise PermissionError("You can only accept bids on your own listings.")
    if listing.status != CropListing.Status.OPEN:
        raise ValueError("Listing is no longer open.")
    if bid.status not in (Bid.Status.ACTIVE, Bid.Status.OUTBID):
        raise ValueError("Selected bid cannot be accepted.")

    bid.status = Bid.Status.ACCEPTED
    bid.save(update_fields=["status"])

    listing.bids.exclude(id=bid.id).update(status=Bid.Status.REJECTED)
    listing.status = CropListing.Status.ACCEPTED
    listing.current_highest_bid = bid.amount
    listing.save(update_fields=["status", "current_highest_bid", "updated_at"])

    receipt_number = f"AGRI-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    tx = Transaction.objects.create(
        listing=listing,
        bid=bid,
        farmer=farmer,
        buyer=bid.buyer,
        amount=bid.amount,
        verification_status=Transaction.VerificationStatus.AWAITING_PROOF,
        receipt_number=receipt_number,
    )

    event_bus.publish(
        "bid_accepted",
        {
            "listing_id": listing.id,
            "bid_id": bid.id,
            "buyer_id": bid.buyer_id,
            "farmer_id": farmer.id,
            "amount": float(tx.amount),
            "transaction": serialize_transaction(tx),
        },
    )
    return tx


@transaction.atomic
def reject_bid(bid_id: int, farmer: User) -> Bid:
    bid = Bid.objects.select_for_update().select_related("listing").get(id=bid_id)
    listing = CropListing.objects.select_for_update().get(id=bid.listing_id)
    if listing.farmer_id != farmer.id:
        raise PermissionError("You can only reject bids on your own listings.")
    if listing.status != CropListing.Status.OPEN:
        raise ValueError("Cannot reject bids on a closed listing.")
    bid.status = Bid.Status.REJECTED
    bid.save(update_fields=["status"])

    next_highest = (
        listing.bids.filter(status__in=[Bid.Status.ACTIVE, Bid.Status.OUTBID])
        .order_by("-amount")
        .first()
    )
    if next_highest:
        next_highest.status = Bid.Status.ACTIVE
        next_highest.save(update_fields=["status"])
        listing.current_highest_bid = next_highest.amount
    else:
        listing.current_highest_bid = Decimal("0.00")
    listing.save(update_fields=["current_highest_bid", "updated_at"])

    event_bus.publish(
        "bid_rejected",
        {
            "listing_id": listing.id,
            "bid_id": bid.id,
            "current_highest_bid": float(listing.current_highest_bid),
        },
    )
    return bid


def _validate_image_file(uploaded_file) -> None:
    if not uploaded_file:
        raise ValueError("Payment screenshot image is required.")
    if uploaded_file.size > 5 * 1024 * 1024:
        raise ValueError("Screenshot file size must be under 5 MB.")
    try:
        uploaded_file.seek(0)
        img = Image.open(uploaded_file)
        img.verify()
        uploaded_file.seek(0)
    except Exception as exc:
        raise ValueError("Uploaded file must be a valid PNG, JPG, or WEBP image.") from exc


@transaction.atomic
def submit_payment_proof(
    tx_id: int,
    buyer: User,
    utr_number: str,
    screenshot_file,
    payment_method: str = Transaction.PaymentMethod.UPI,
) -> Transaction:
    tx = Transaction.objects.select_for_update().select_related("listing", "farmer").get(id=tx_id)
    if tx.buyer_id != buyer.id:
        raise PermissionError("You can only submit payment proof for your own won bids.")
    if tx.verification_status == Transaction.VerificationStatus.VERIFIED:
        raise ValueError("This transaction has already been verified.")

    ok, cleaned_utr, err = validate_utr_number(utr_number)
    if not ok:
        raise ValueError(err)

    if Transaction.objects.filter(utr_number=cleaned_utr).exclude(id=tx.id).exists():
        raise ValueError("This UTR number has already been used in another transaction.")

    if screenshot_file:
        _validate_image_file(screenshot_file)
        tx.payment_screenshot = screenshot_file
    elif not tx.payment_screenshot:
        raise ValueError("Please upload your payment screenshot along with the UTR number.")

    if payment_method not in dict(Transaction.PaymentMethod.choices):
        payment_method = Transaction.PaymentMethod.UPI

    # Optional prepaid wallet debit if buyer chooses wallet settlement
    if payment_method == Transaction.PaymentMethod.WALLET:
        wallet = Wallet.objects.select_for_update().get_or_create(buyer=buyer)[0]
        if wallet.balance < tx.amount:
            raise ValueError(
                f"Insufficient wallet balance (INR {wallet.balance}). Top up wallet or pay via UPI/Bank Transfer."
            )
        wallet.balance -= tx.amount
        wallet.save(update_fields=["balance", "updated_at"])
        WalletTransaction.objects.create(
            wallet=wallet,
            tx_type=WalletTransaction.TxType.DEBIT,
            amount=tx.amount,
            reference_code=f"WLT-DEB-{tx.receipt_number}-{uuid.uuid4().hex[:4].upper()}",
            description=f"Escrow payment for {tx.listing.crop_name} (UTR: {cleaned_utr})",
            status="completed",
        )

    tx.payment_method = payment_method
    tx.utr_number = cleaned_utr
    tx.verification_status = Transaction.VerificationStatus.PROOF_SUBMITTED
    tx.proof_submitted_at = timezone.now()
    tx.admin_notes = ""
    tx.save()

    event_bus.publish(
        "payment_proof_submitted",
        {"transaction": serialize_transaction(tx)},
    )
    return tx


@transaction.atomic
def admin_verify_payment_proof(
    tx_id: int,
    admin_user: User,
    decision: str,
    notes: str = "",
) -> Transaction:
    tx = Transaction.objects.select_for_update().select_related("listing", "farmer", "buyer").get(id=tx_id)
    if tx.verification_status == Transaction.VerificationStatus.VERIFIED:
        raise ValueError("Transaction is already verified.")
    if tx.verification_status not in (
        Transaction.VerificationStatus.PROOF_SUBMITTED,
        Transaction.VerificationStatus.REJECTED,
    ):
        raise ValueError("Buyer has not submitted payment proof yet.")

    if decision == "verify":
        tx.verification_status = Transaction.VerificationStatus.VERIFIED
        tx.verified_by = admin_user
        tx.verified_at = timezone.now()
        tx.admin_notes = notes or "UTR and payment screenshot verified by Admin."
        tx.save()

        tx.listing.status = CropListing.Status.COMPLETED
        tx.listing.save(update_fields=["status", "updated_at"])

        award_points(
            tx.farmer,
            150,
            f"Completed sale of {tx.listing.crop_name} ({tx.receipt_number})",
            reference_code=tx.receipt_number,
        )
        award_points(
            tx.buyer,
            50,
            f"Verified direct purchase ({tx.receipt_number})",
            reference_code=tx.receipt_number,
        )
        event_bus.publish("payment_verified", {"transaction": serialize_transaction(tx)})
        return tx

    if decision == "reject":
        # Refund prepaid wallet automatically if buyer had paid via wallet
        if tx.payment_method == Transaction.PaymentMethod.WALLET:
            wallet = Wallet.objects.select_for_update().get_or_create(buyer=tx.buyer)[0]
            wallet.balance += tx.amount
            wallet.save(update_fields=["balance", "updated_at"])
            WalletTransaction.objects.create(
                wallet=wallet,
                tx_type=WalletTransaction.TxType.REFUND,
                amount=tx.amount,
                reference_code=f"WLT-REF-{uuid.uuid4().hex[:8].upper()}",
                description=f"Auto-refund for rejected payment proof ({tx.receipt_number})",
                status="completed",
            )

        tx.verification_status = Transaction.VerificationStatus.REJECTED
        tx.verified_by = admin_user
        tx.admin_notes = notes or "UTR / screenshot could not be matched. Please re-upload clear proof."
        tx.save()
        event_bus.publish("payment_rejected", {"transaction": serialize_transaction(tx)})
        return tx

    raise ValueError("Decision must be 'verify' or 'reject'.")


@transaction.atomic
def wallet_topup(buyer: User, amount: Decimal, gateway_ref: Optional[str] = None) -> WalletTransaction:
    if amount <= Decimal("0") or amount > Decimal("500000"):
        raise ValueError("Top-up amount must be between INR 1 and INR 5,00,000.")
    wallet = Wallet.objects.select_for_update().get_or_create(buyer=buyer)[0]
    wallet.balance += amount
    wallet.save(update_fields=["balance", "updated_at"])
    ref = gateway_ref or f"SBX-PAY-{uuid.uuid4().hex[:8].upper()}"
    return WalletTransaction.objects.create(
        wallet=wallet,
        tx_type=WalletTransaction.TxType.TOPUP,
        amount=amount,
        reference_code=ref,
        description="Sandbox Payment Gateway Top-Up",
        status="completed",
    )


@transaction.atomic
def wallet_refund(buyer: User, amount: Decimal, reason: str = "Refund processed") -> WalletTransaction:
    if amount <= Decimal("0"):
        raise ValueError("Refund amount must be positive.")
    wallet = Wallet.objects.select_for_update().get_or_create(buyer=buyer)[0]
    wallet.balance += amount
    wallet.save(update_fields=["balance", "updated_at"])
    return WalletTransaction.objects.create(
        wallet=wallet,
        tx_type=WalletTransaction.TxType.REFUND,
        amount=amount,
        reference_code=f"REF-{uuid.uuid4().hex[:8].upper()}",
        description=reason[:250],
        status="completed",
    )


@transaction.atomic
def purchase_equipment(user: User, item_id: int, quantity: int, points_to_redeem: int) -> EquipmentOrder:
    if quantity < 1:
        raise ValueError("Quantity must be at least 1.")
    item = EquipmentItem.objects.select_for_update().get(id=item_id, is_active=True)
    if item.stock < quantity:
        raise ValueError(f"Only {item.stock} units available in stock.")

    original_total = item.price * Decimal(quantity)
    sponsor_discount = (original_total * Decimal(item.sponsor_discount_pct) / Decimal("100")).quantize(
        Decimal("0.01")
    )
    member_discount = (original_total * Decimal(item.member_discount_pct) / Decimal("100")).quantize(
        Decimal("0.01")
    )
    after_exclusive = max(Decimal("0.00"), original_total - sponsor_discount - member_discount)

    available_points = user.reward_points_balance
    max_allowed_for_order = item.max_points_redeemable * quantity
    usable_points = max(0, min(points_to_redeem, available_points, max_allowed_for_order))
    # 1 loyalty point = INR 1 equipment discount (capped so final payable >= 0)
    points_discount = min(Decimal(usable_points), after_exclusive)
    actual_points_used = int(points_discount)
    final_payable = (after_exclusive - points_discount).quantize(Decimal("0.01"))

    if actual_points_used > 0:
        award_points(
            user,
            -actual_points_used,
            f"Redeemed on {item.name} x{quantity}",
            reference_code=f"EQP-{uuid.uuid4().hex[:6].upper()}",
        )

    item.stock -= quantity
    item.save(update_fields=["stock"])

    return EquipmentOrder.objects.create(
        user=user,
        item=item,
        quantity=quantity,
        original_total=original_total,
        sponsor_discount_amount=sponsor_discount,
        member_discount_amount=member_discount,
        points_redeemed=actual_points_used,
        points_discount_amount=points_discount,
        final_payable=final_payable,
        status="confirmed",
    )


def serialize_withdrawal(w: FarmerWithdrawal) -> dict:
    return {
        "id": w.id,
        "farmer_id": w.farmer_id,
        "farmer_name": w.farmer.full_name or w.farmer.username,
        "amount": float(w.amount),
        "payout_method": w.payout_method,
        "destination_label": w.destination_label,
        "ifsc_code": w.ifsc_code,
        "account_holder": w.account_holder,
        "reference_code": w.reference_code,
        "status": w.status,
        "created_at": w.created_at.isoformat(),
    }


def get_farmer_earnings_summary(farmer: User) -> dict:
    verified_total = (
        Transaction.objects.filter(
            farmer=farmer, verification_status=Transaction.VerificationStatus.VERIFIED
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    pending_total = (
        Transaction.objects.filter(
            farmer=farmer,
            verification_status__in=[
                Transaction.VerificationStatus.AWAITING_PROOF,
                Transaction.VerificationStatus.PROOF_SUBMITTED,
            ],
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    withdrawn_total = (
        FarmerWithdrawal.objects.filter(farmer=farmer)
        .exclude(status=FarmerWithdrawal.Status.REJECTED)
        .aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    available = max(Decimal("0.00"), verified_total - withdrawn_total)
    withdrawals = [serialize_withdrawal(w) for w in FarmerWithdrawal.objects.filter(farmer=farmer)[:40]]
    return {
        "total_verified_earnings": float(verified_total),
        "pending_settlement": float(pending_total),
        "total_withdrawn": float(withdrawn_total),
        "available_balance": float(available),
        "withdrawals": withdrawals,
    }


@transaction.atomic
def request_farmer_withdrawal(
    farmer: User,
    amount: Decimal,
    payout_method: str,
    upi_id: str = "",
    account_number: str = "",
    ifsc_code: str = "",
    account_holder: str = "",
) -> FarmerWithdrawal:
    # Lock farmer row to serialize concurrent withdrawal requests
    locked_farmer = User.objects.select_for_update().get(id=farmer.id)
    if amount < Decimal("100.00"):
        raise ValueError("Minimum withdrawal amount is INR 100.")

    summary = get_farmer_earnings_summary(locked_farmer)
    available = Decimal(str(summary["available_balance"]))
    if amount > available:
        raise ValueError(
            f"Requested amount INR {amount} exceeds available verified earnings of INR {available}."
        )

    method = (payout_method or FarmerWithdrawal.PayoutMethod.UPI).strip().lower()
    if method == FarmerWithdrawal.PayoutMethod.UPI:
        cleaned_upi = (upi_id or "").strip()
        if not re.fullmatch(r"[\w.\-]{2,60}@[a-zA-Z]{2,30}", cleaned_upi):
            raise ValueError("Enter a valid UPI ID (e.g., ramesh@upi or 9876543210@ybl).")
        destination_label = cleaned_upi
        cleaned_ifsc = ""
        holder = (account_holder or locked_farmer.full_name or locked_farmer.username).strip()
    elif method == FarmerWithdrawal.PayoutMethod.BANK_TRANSFER:
        digits = re.sub(r"\D", "", account_number or "")
        if len(digits) < 9 or len(digits) > 18:
            raise ValueError("Enter a valid bank account number (9 to 18 digits).")
        cleaned_ifsc = (ifsc_code or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", cleaned_ifsc):
            raise ValueError("Enter a valid 11-character IFSC code (e.g., SBIN0001234).")
        holder = (account_holder or locked_farmer.full_name or locked_farmer.username).strip()
        destination_label = f"Bank A/C XXXX{digits[-4:]}"
    else:
        raise ValueError("Invalid payout method. Choose 'upi' or 'bank_transfer'.")

    ref = f"PAYOUT-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
    withdrawal = FarmerWithdrawal.objects.create(
        farmer=locked_farmer,
        amount=amount,
        payout_method=method,
        destination_label=destination_label,
        ifsc_code=cleaned_ifsc,
        account_holder=holder,
        reference_code=ref,
        status=FarmerWithdrawal.Status.COMPLETED,
    )
    event_bus.publish("farmer_withdrawal", {"withdrawal": serialize_withdrawal(withdrawal)})
    return withdrawal
