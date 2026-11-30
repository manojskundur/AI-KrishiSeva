"""
AgriConnect AI Agent: Explains market prices, recommends target mandis and best bids,
and guides farmers/buyers step-by-step in multiple Indian languages.
Supports optional Gemini API integration via GEMINI_API_KEY, with a grounded local
context-aware fallback so it works reliably offline during hackathon demos.
"""

import json
import os
import urllib.request
from typing import Any, Dict, Optional

from core.models import CropListing, User

from .languages import get_language_meta, get_template
from .ml_predictor import DEFAULT_CROP_BASELINES, predict_crop_price

KNOWN_CROPS = list(DEFAULT_CROP_BASELINES.keys()) + ["Rice", "Paddy", "Cotton", "Sugarcane", "Ragi"]


def _detect_crop(text: str) -> str:
    lower = text.lower()
    for crop in KNOWN_CROPS:
        key = crop.split()[0].lower()
        if key in lower:
            return "Paddy (Rice)" if key in ("rice", "paddy") else crop
    return "Tomato"


def _detect_intent(text: str) -> str:
    lower = text.lower()
    if any(w in lower for w in ("bid", "offer", "accept", "reject", "बोली", "ಬಿಡ್", "स्वीकार", "ಒಪ್ಪಿ")):
        return "bid_advice"
    if any(w in lower for w in ("list", "sell", "post", "upload", "फसल", "सूची", "ಬೆಳೆ", "ಮಾರಾಟ")):
        return "list_guide"
    if any(w in lower for w in ("utr", "screenshot", "pay", "wallet", "payment", "भुगतान", "ಪಾವತಿ", "ಸ್ಕ್ರೀನ್")):
        return "payment_guide"
    if any(w in lower for w in ("point", "reward", "equipment", "seed", "discount", "पॉइंट", "रिवॉर्ड", "ಪಾಯಿಂಟ್")):
        return "rewards_info"
    if any(w in lower for w in ("price", "rate", "mandi", "forecast", "predict", "market", "भाव", "मंडी", "ಬೆಲೆ", "ಮಂಡಿ")):
        return "price_check"
    return "general"


def _call_gemini_if_configured(prompt: str, context_summary: str, lang_name: str) -> Optional[str]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.0-flash:generateContent?key={api_key}"
    )
    system_prompt = (
        f"You are AI-KrishiSeva, a concise agricultural market advisor for Indian farmers and buyers. "
        f"Reply strictly in {lang_name}. Use only the verified live context below. "
        f"Keep answers under 80 words and practical.\n\nContext:\n{context_summary}"
    )
    payload = json.dumps(
        {
            "contents": [{"parts": [{"text": f"{system_prompt}\n\nUser question: {prompt}"}]}]
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            candidates = data.get("candidates") or []
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts and parts[0].get("text"):
                    return parts[0]["text"].strip()
    except Exception:
        return None
    return None


def generate_ai_reply(user: Optional[User], message: str, language: str = "en") -> Dict[str, Any]:
    lang_meta = get_language_meta(language)
    lang_code = lang_meta["code"]
    text = (message or "").strip()

    # Check user's open listings for grounded bid recommendations
    user_listing = None
    if user and user.role == User.Role.FARMER:
        user_listing = CropListing.objects.filter(farmer=user, status=CropListing.Status.OPEN).first()
    if not user_listing:
        user_listing = CropListing.objects.filter(status=CropListing.Status.OPEN).first()

    crop = _detect_crop(text) if text else (user_listing.crop_name if user_listing else "Tomato")
    if text and crop == "Tomato" and "tomato" not in text.lower() and "टमाटर" not in text and "ಟೊಮೆಟೊ" not in text and user_listing:
        crop = user_listing.crop_name

    forecast = predict_crop_price(crop, quality_grade="A")
    intent = _detect_intent(text) if text else "greeting"

    if intent == "greeting":
        fallback_reply = get_template(lang_code, "greeting")
    elif intent == "price_check":
        fallback_reply = get_template(lang_code, "price_template").format(
            crop=forecast["crop_name"],
            grade=forecast["quality_grade"],
            avg=forecast["current_avg_modal"],
            pred=forecast["predicted_modal_price"],
            trend=forecast["trend"],
            best_mandi=forecast["best_mandi"],
            best_price=forecast["best_mandi_price"],
        )
    elif intent == "bid_advice" and user_listing:
        highest = float(user_listing.current_highest_bid)
        min_p = float(user_listing.min_price)
        if highest <= 0:
            fallback_reply = get_template(lang_code, "bid_advice_none").format(
                crop=user_listing.crop_name,
                pred=forecast["predicted_modal_price"],
            )
        elif highest >= min_p * 1.05:
            pct = ((highest - min_p) / max(min_p, 1.0)) * 100.0
            fallback_reply = get_template(lang_code, "bid_advice_accept").format(
                crop=user_listing.crop_name,
                highest=highest,
                min_price=min_p,
                pct=pct,
            )
        else:
            fallback_reply = get_template(lang_code, "bid_advice_wait").format(
                crop=user_listing.crop_name,
                highest=highest,
                min_price=min_p,
                best_mandi=forecast["best_mandi"],
            )
    elif intent == "list_guide":
        fallback_reply = get_template(lang_code, "list_guide")
    elif intent == "payment_guide":
        fallback_reply = get_template(lang_code, "payment_guide")
    elif intent == "rewards_info":
        pts = user.reward_points_balance if user else 100
        fallback_reply = get_template(lang_code, "rewards_info").format(points=pts)
    else:
        fallback_reply = (
            get_template(lang_code, "greeting")
            + " "
            + get_template(lang_code, "price_template").format(
                crop=forecast["crop_name"],
                grade=forecast["quality_grade"],
                avg=forecast["current_avg_modal"],
                pred=forecast["predicted_modal_price"],
                trend=forecast["trend"],
                best_mandi=forecast["best_mandi"],
                best_price=forecast["best_mandi_price"],
            )
        )

    context_summary = (
        f"Crop: {forecast['crop_name']}, Avg Mandi Price: INR {forecast['current_avg_modal']}/qtl, "
        f"ML Forecast: INR {forecast['predicted_modal_price']}/qtl ({forecast['trend']}), "
        f"Best Mandi: {forecast['best_mandi']} (INR {forecast['best_mandi_price']}). "
        f"User Role: {user.role if user else 'guest'}, Reward Points: {user.reward_points_balance if user else 0}."
    )
    llm_reply = _call_gemini_if_configured(text, context_summary, lang_meta["name"]) if text else None

    return {
        "reply": llm_reply or fallback_reply,
        "intent": intent,
        "language": lang_meta,
        "engine": "gemini-2.0-flash" if llm_reply else "AI-KrishiSeva Grounded Indic Engine",
        "market_snapshot": {
            "crop_name": forecast["crop_name"],
            "predicted_modal_price": forecast["predicted_modal_price"],
            "best_mandi": forecast["best_mandi"],
            "trend": forecast["trend"],
        },
    }
