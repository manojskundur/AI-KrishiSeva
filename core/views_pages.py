"""
HTML page views for AgriConnect AI:
- Public Landing Page
- Separate Login / Registration pages for Farmer, Buyer, and Admin
- Separate Role-Protected Dashboards for Farmer, Buyer, and Admin
- Interactive API Documentation page
"""

from django.conf import settings
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render

from ai_ml.languages import SCHEDULED_LANGUAGES

from .models import CropListing, EquipmentOrder, Transaction, User
from .reporting import build_equipment_invoice_context, build_transaction_invoice_context
from .security import page_role_required


def landing_page(request):
    open_listings_count = CropListing.objects.filter(status=CropListing.Status.OPEN).count()
    farmers_count = User.objects.filter(role=User.Role.FARMER).count()
    verified_deals_count = Transaction.objects.filter(
        verification_status=Transaction.VerificationStatus.VERIFIED
    ).count()
    return render(
        request,
        "landing.html",
        {
            "open_listings_count": open_listings_count,
            "farmers_count": farmers_count,
            "verified_deals_count": verified_deals_count,
            "languages_count": len(SCHEDULED_LANGUAGES),
        },
    )


def login_farmer_page(request):
    if request.user.is_authenticated and request.user.role == User.Role.FARMER:
        return redirect("farmer_dashboard")
    return render(
        request,
        "auth/login_otp.html",
        {
            "role": "farmer",
            "role_title": "Farmer Portal",
            "accent": "emerald",
            "mode": "login",
            "sandbox_mode": settings.SANDBOX_MODE,
            "languages": SCHEDULED_LANGUAGES,
            "demo_mobile": "9876543210",
            "demo_aadhaar": "234567890123",
        },
    )


def register_farmer_page(request):
    if request.user.is_authenticated and request.user.role == User.Role.FARMER:
        return redirect("farmer_dashboard")
    return render(
        request,
        "auth/login_otp.html",
        {
            "role": "farmer",
            "role_title": "Farmer Free Registration",
            "accent": "emerald",
            "mode": "register",
            "sandbox_mode": settings.SANDBOX_MODE,
            "languages": SCHEDULED_LANGUAGES,
            "demo_mobile": "",
            "demo_aadhaar": "",
        },
    )


def login_buyer_page(request):
    if request.user.is_authenticated and request.user.role == User.Role.BUYER:
        return redirect("buyer_dashboard")
    return render(
        request,
        "auth/login_otp.html",
        {
            "role": "buyer",
            "role_title": "Buyer Portal",
            "accent": "amber",
            "mode": "login",
            "sandbox_mode": settings.SANDBOX_MODE,
            "languages": SCHEDULED_LANGUAGES,
            "demo_mobile": "9845011223",
            "demo_aadhaar": "345678901234",
        },
    )


def register_buyer_page(request):
    if request.user.is_authenticated and request.user.role == User.Role.BUYER:
        return redirect("buyer_dashboard")
    return render(
        request,
        "auth/login_otp.html",
        {
            "role": "buyer",
            "role_title": "Buyer Registration",
            "accent": "amber",
            "mode": "register",
            "sandbox_mode": settings.SANDBOX_MODE,
            "languages": SCHEDULED_LANGUAGES,
            "demo_mobile": "",
            "demo_aadhaar": "",
        },
    )


def login_admin_page(request):
    if request.user.is_authenticated and request.user.role == User.Role.ADMIN:
        return redirect("admin_dashboard")
    return render(
        request,
        "auth/login_admin.html",
        {"sandbox_mode": settings.SANDBOX_MODE},
    )


@page_role_required(User.Role.FARMER)
def farmer_dashboard_page(request):
    return render(
        request,
        "dashboards/farmer_dashboard.html",
        {"user": request.user, "languages": SCHEDULED_LANGUAGES},
    )


@page_role_required(User.Role.BUYER)
def buyer_dashboard_page(request):
    return render(
        request,
        "dashboards/buyer_dashboard.html",
        {"user": request.user, "languages": SCHEDULED_LANGUAGES},
    )


@page_role_required(User.Role.ADMIN)
def admin_dashboard_page(request):
    return render(
        request,
        "dashboards/admin_dashboard.html",
        {"user": request.user, "languages": SCHEDULED_LANGUAGES},
    )


def api_docs_page(request):
    return render(request, "api_docs.html")


def transaction_invoice_page(request, tx_id: int):
    if not request.user.is_authenticated:
        return redirect("landing")
    tx = get_object_or_404(
        Transaction.objects.select_related("listing", "farmer", "buyer", "verified_by"),
        id=tx_id,
    )
    if request.user.role != User.Role.ADMIN and request.user.id not in (tx.farmer_id, tx.buyer_id):
        return HttpResponseForbidden("You do not have permission to view this invoice.")
    return render(request, "invoices/invoice_transaction.html", build_transaction_invoice_context(tx))


def equipment_invoice_page(request, order_id: int):
    if not request.user.is_authenticated:
        return redirect("landing")
    order = get_object_or_404(EquipmentOrder.objects.select_related("item", "user"), id=order_id)
    if request.user.role != User.Role.ADMIN and request.user.id != order.user_id:
        return HttpResponseForbidden("You do not have permission to view this invoice.")
    return render(request, "invoices/invoice_equipment.html", build_equipment_invoice_context(order))
