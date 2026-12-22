# Harborlight — Universal International Food Pantry Platform Roadmap

This file mirrors the approved PR roadmap for transforming Harborlight into a universal international food pantry platform across 6 PRs (`PR-INTL-01` through `PR-INTL-06`):

- **PR-INTL-01:** Worldwide Localization Engine (6 languages + Arabic RTL, configurable currencies, metric/imperial units, international postal codes)
- **PR-INTL-02:** True Offline-First Installable PWA (dynamic per-pantry manifest, Service Worker, IndexedDB offline sync queue with idempotency)
- **PR-INTL-03:** Global Barcode Food Scanner (Open Food Facts) & Dignity-First Opaque Household QR Pantry Card
- **PR-INTL-04:** Self-Serve Team Invite Links (`/invite/{token}`) & Multilingual Driver/Recipient Notifications
- **PR-INTL-05:** Configurable Global Demographics & Dietary Flags, Regional Grant Packs (`us_tefap`, `ca_foodbanks`, `uk_trussell`, `intl_ngo`), Registration Rate Limiting & Zero-PII Super-Admin Console
- **PR-INTL-06:** Intense Playwright E2E, Bug, Chaos & Design-Standard Verification Gate (`qa/test_universal_international_e2e.py`)

All PRs strictly uphold `DESIGN.md` standards, admin-only recipient PII protection, and `org_id` + PostgreSQL RLS tenant isolation.
