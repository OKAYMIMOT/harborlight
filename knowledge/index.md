---
okf_version: "0.2"
type: Project Index
title: Harborlight — Community Pantry Operations
description: Project knowledge index, architecture overview, and handoff state for OKAYMIMOT/harborlight.
tags: [harborlight, nonprofit, fastapi, postgresql, aws, okf]
status: active
generated:
  by: antigravity-cli
  at: 2026-12-07T15:15:00-08:00
---

# Harborlight — Community Pantry Operations

* **Path**: `C:\Users\miles\harborlight`
* **Repository**: [`github.com/OKAYMIMOT/harborlight`](https://github.com/OKAYMIMOT/harborlight)
* **Active Branch**: `main`
* **Tech Stack**: FastAPI, Python 3.13, vanilla HTML/CSS/JS (`static/`), SQLite / PostgreSQL (forced tenant RLS), Docker, Terraform (AWS S3 + KMS + GitHub OIDC), GitHub Actions CI, Chromium E2E.

## Product Objectives

1. **Intelligent Intake** — Receive, extract, categorize, prioritize, and triage assistance applications (staff workspace + anonymous public intake).
2. **Resource Management** — Track inventory, receipts/distributions, reservations, shortages, volunteers, shifts, donors, and external referrals.
3. **Staff Assistant & Reporting** — Answer operational questions from live database aggregates and generate weekly briefs.
4. **Communications** — Draft and approve communications with consent tracking and gated admin-only delivery.
5. **Security & Privacy** — TOTP MFA, tamper-evident SHA-256 audit chain, encrypted backups, and admin privacy export/redaction controls.

## Knowledge Bundle

* [Frontend & UI Design System](./app/index.md): Modernized Harborlight UI/UX architecture, design tokens, and E2E selector contracts.
* [Session Log & Handoff](./log.md): Chronological engineering log and session handovers.
