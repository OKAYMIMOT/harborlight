# Harborlight — Nonprofit Pilot & Production Sign-Off Packet

**Live Pilot URL:** `https://harborlight-szwo.onrender.com/`  
**Database:** Managed PostgreSQL 16 (`harborlight-db`, Oregon)  
**Status:** Ready for Fictional-Data Pilot — *Do not enter real beneficiary or donor PII until Section 3 is signed.*

---

## 1. 15-Minute Fictional-Data Pilot Walkthrough
1. Sign in at `https://harborlight-szwo.onrender.com/`.
2. Click **Load Pilot Data** in the top **Pilot & Impact** bar to populate fictional pantry inventory and sample assistance requests.
3. Click **Quick Smart Intake**, paste a messy English or Spanish request note, and verify the extracted fields for staff review.
4. Click **Warm Handoff** to generate a consent-scoped referral code for a partner pantry.
5. Click **Grant Impact CSV** to download `harborlight-grant-impact.csv`, then click **Pilot Feedback** to record ease-of-use and time-saved observations.

---

## 2. Backup, Restore Drill & Audit Verification Record
Complete once AWS S3 backup environment variables (`BACKUP_ENCRYPTION_KEY`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `S3_BACKUP_BUCKET`) are configured in Render:

- [ ] **Encrypted Backup Created:** `scripts/backup_db.py` succeeded — Date: `__________`
- [ ] **Staging Restore Drill Verified:** `scripts/restore_db.py` succeeded — Date: `__________`
- [ ] **Audit Hash-Chain Verified:** `GET /api/admin/audit/verify` passed — Date: `__________`
- [ ] **Off-Host Audit Export Tested:** `GET /api/admin/audit/export-ndjson` downloaded — Date: `__________`
- [ ] **Admin TOTP MFA Enforced:** `MFA_REQUIRED_FOR_ADMINS=true` confirmed — Date: `__________`

---

## 3. Organizational Privacy & Security Sign-Off
By signing below, the organization confirms it has reviewed `docs/PRIVACY_DATA_MAP.md`, `docs/THREAT_MODEL.md`, and `docs/PRODUCTION_READINESS_CHECKLIST.md`, and authorizes Harborlight for production use with real beneficiary and donor data.

- **Organization Name:** `________________________________________`
- **Executive Director / Authorized Signer:** `________________________________________`
- **Signature & Date:** `________________________________________`
- **Security / Privacy Reviewer (if applicable):** `________________________________________`
