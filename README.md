# AI-KrishiSeva — Direct Farmer-to-Buyer Live Bidding & Multilingual AI Platform

Built for the **JNNCE CSE "Coder: An Xtreme Debugger"** hackathon problem statement. AI-KrishiSeva acts as a transparent "stock market for crops", removing middlemen so farmers receive fair market value directly from Aadhaar-verified buyers.

## Architecture Overview

```mermaid
flowchart LR
    U1[Farmer Portal\n/login/farmer] --> API[Django 6.1 REST + SSE API]
    U2[Buyer Portal\n/login/buyer] --> API
    U3[Admin Portal\n/login/admin] --> API
    API --> DB[(SQLite / PostgreSQL\nModels + Schema)]
    API --> SSE[Real-Time Bidding Bus\nServer-Sent Events]
    API --> ML[ML Price Forecaster\nAgmarknet Time-Series]
    API --> AI[Multilingual AI & Voice\n22 Indian Languages Registry]
```

## Key Features Implemented (All 9 Modules + Custom Requirements)
1. **Separate Login Pages & Aadhaar KYC**:
   - Dedicated portals: `/login/farmer/`, `/register/farmer/`, `/login/buyer/`, `/register/buyer/`, and `/login/admin/`.
   - **Farmer & Buyer Aadhaar Requirement**: 12-digit Aadhaar card validation + Mobile + OTP verification. Aadhaar numbers are never stored in plaintext (salted SHA-256 hash + masked `XXXX-XXXX-1234` display).
   - **100% Free for Farmers**: Zero listing or registration fees.
2. **Three Separate Role Dashboards**:
   - **Farmer Dashboard** (`/farmer/dashboard/`): Free crop listing with photo upload, live incoming bids room, Accept/Reject bid actions, buyer payment proof tracker, loyalty points, equipment store, market intelligence, and multilingual AI voice assistant.
   - **Buyer Dashboard** (`/buyer/dashboard/`): Crop search & filter, real-time bidding, **Won Bids Checkout with Mandatory Payment Screenshot Upload + UTR Number**, optional Prepaid Wallet (sandbox top-up, ledger, receipts), market intelligence, and AI assistant.
   - **Admin Dashboard** (`/admin/dashboard/`): **Payment Proof & UTR Verification Queue** (inspect uploaded screenshots & UTR numbers to verify/reject deals), User & Masked Aadhaar KYC management, Listings/Bids monitor, Wallet Refunds, and Equipment Sponsor Discounts CRUD.
3. **Live Bidding (Real-Time SSE)**: Instant bid updates, outbid alerts, bid acceptance, and UTR submission alerts via `/api/events/stream/`.
4. **Post-Bid Payment Screenshot + UTR Flow**: After Farmer accepts a bid, the winning Buyer submits a unique UTR reference + payment screenshot image. Admin audits and approves the proof, closing the deal and crediting loyalty points.
5. **Buyer Prepaid Wallet**: Sandbox gateway top-up, balance tracking, transaction history, and Admin refunds (funding optional until payment).
6. **Loyalty Rewards**: Non-cash, non-loan loyalty points (`+100` free signup, `+25` crop listing, `+150` verified sale) redeemable in the Equipment Marketplace.
7. **Equipment Marketplace**: Sponsored seeds, fertilizers, and farm tools with company-sponsored % discounts + loyalty points redemption.
8. **Market Intelligence Dashboard**: Historical Agmarknet mandi comparison charts and ML price forecasting.
9. **Multilingual AI & Voice Assistant**: Extensible 22 Scheduled Indian Languages architecture (`ai_ml/languages.py`) with English, Hindi, and Kannada active end-to-end (STT + TTS + AI advisory + optional Gemini API integration).

## Quick Setup & Run

```powershell
# 1. Configure environment (optional for sandbox mode)
copy .env.example .env

# 2. Run database migrations & seed demo data
python manage.py migrate
python manage.py seed_data

# 3. Run automated verification tests
python manage.py test

# 4. Start the local server
python manage.py runserver
```

Open `http://127.0.0.1:8000/` in your browser.

## Demo Credentials (Seeded)
- **Farmer Login** (`/login/farmer/`): Mobile `9876543210` | Aadhaar `234567890123` (Sandbox OTP shown on screen)
- **Buyer Login** (`/login/buyer/`): Mobile `9845011223` | Aadhaar `345678901234` (Sandbox OTP shown on screen)
- **Admin Login** (`/login/admin/`): Username `admin` | Password `Admin@1234`

## Dataset & Tech Attributions
- **Agmarknet / data.gov.in / eNAM**: Sample agricultural mandi price structures and historical datasets.
- **AI4Bharat / Bhashini**: Multilingual Indic speech and NLP adapter architecture across 22 scheduled Indian languages.
