# Infrastructure Plan — Harborlight Big Bear Food Bank (PR QA-39)

## 1. Objective & Scope
This document defines the production hosting architecture, vendor evaluation, cost profile, and operational requirements for the Harborlight Big Bear Food Bank deployment.

> **Governance Note:** No single PaaS (such as Render) is assumed to be available or approved. Hosting selection is evaluated on portability, nonprofit cost efficiency, data isolation, and operational reliability.

## 2. Hosting Option Evaluation
| Option | Strengths | Trade-offs | Recommendation |
| --- | --- | --- | --- |
| **AWS (ECS Fargate / EC2 + RDS PostgreSQL + S3 + KMS)** | Full VPC isolation, managed PostgreSQL with automated backups, native KMS encryption, Terraform IaC already present in `infra/aws/terraform/`. | Slightly higher initial setup than PaaS. | **Primary Approved Option** |
| **Self-Hosted / Nonprofit VPS + Docker Compose (`docker-compose.prod.yml`)** | Lowest predictable monthly cost (~$35–$60/mo), zero vendor lock-in, identical container image (`Dockerfile`). | Requires host OS patching and off-host backup verification. | **Approved Fallback / Pilot Option** |
| **Managed PaaS (e.g., Render / Fly.io)** | Fast initial deployment. | Not pre-approved; limited VPC/KMS control. | **Not Assumed / Deferred** |

## 3. Production Architecture Components
1. **Application Tier:** Containerized FastAPI application (`uvicorn app.main:app`) running as non-root UID `10001` with read-only root filesystem, minimum 2 replicas in production behind a TLS-terminating reverse proxy / ALB.
2. **Database Tier:** Production PostgreSQL 16 with SSL/TLS enforced (`sslmode=require`), automated daily snapshots, point-in-time recovery (PITR), and dedicated application role with least-privilege schema permissions.
3. **HTTPS & DNS:**
   - Primary domain: `app.harborlight-bigbear.org` (production) and `staging.harborlight-bigbear.org` (staging).
   - Automated TLS 1.2+ certificates (ACM or Let's Encrypt) with HSTS and HTTP-to-HTTPS redirect.
4. **Secrets Management:** AWS Secrets Manager / KMS (or HashiCorp Vault) with key rotation tracking via `/api/v1/deployment/secrets`. Raw secrets are never committed to source control.
5. **Persistent Storage:** Encrypted S3 bucket (with lifecycle policy in `infra/aws/s3-lifecycle.json`) for database backups, exports, and audit archives; ephemeral container root filesystems.
6. **Background Workers:** Dedicated worker process/container sharing the same image for scheduled backups, notification delivery, and alert checks.
7. **Monitoring, Alerts & Health Checks:**
   - Liveness/readiness probes on `GET /health` and `GET /api/v1/monitoring/health`.
   - Operational alerts configured per `docs/production/ALERTING_MATRIX.md` and `docs/production/MONITORING_PLAN.md`.
8. **Database Migrations:** Versioned forward-only migrations executed as a pre-deploy step before shifting traffic to new replicas, with pre-migration snapshot taken automatically.

## 4. Estimated Monthly Cost & Operational Requirements
- **Compute (2x small containers + worker):** ~$30–$50/month
- **Managed PostgreSQL (db.t4g.micro / small, Multi-AZ optional):** ~$20–$45/month
- **S3 Backups + KMS + CloudWatch Logs:** ~$5–$15/month
- **Total Estimated Production Cost:** ~$55–$110/month (eligible for AWS Nonprofit Credit Program).

## 5. Environment Isolation & Data Safety
- `staging` and `production` use separate databases, separate secret namespaces, separate S3 prefixes, and separate DNS records.
- **No real beneficiary PII** is ever loaded into staging or used during infrastructure verification tests. Synthetic/seeded test fixtures only.
