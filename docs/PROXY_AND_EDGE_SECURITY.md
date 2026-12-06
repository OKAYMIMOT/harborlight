# Trusted proxy and edge security runbook

## Purpose

Harborlight derives the client address from the ASGI connection (request.client.host) for login throttling, password-recovery throttling, and public-intake throttling. In a reverse-proxy deployment, this value is safe and useful only when the application trusts forwarded headers exclusively from the actual ingress proxy.

Do not add application code that blindly trusts arbitrary X-Forwarded-For, Forwarded, or X-Real-IP values.

## Required deployment configuration

1. Identify every network hop between the public internet and the Uvicorn process.
2. Obtain the hosting provider's current, authoritative ingress-proxy IP ranges or configure a private network path with a stable trusted proxy address.
3. Configure Uvicorn's FORWARDED_ALLOW_IPS environment variable with only the exact trusted proxy IP addresses/CIDR ranges supported by the hosting platform.
4. Ensure the application service cannot be reached directly from the public internet while trusting those proxy ranges.
5. Do not set FORWARDED_ALLOW_IPS=* on a publicly reachable application service. A wildcard would allow a direct client to forge forwarded client addresses.
6. If the hosting provider does not publish stable proxy ranges, use a private service network or provider-supported trusted-proxy mechanism. Do not guess ranges or copy transient addresses from request logs.
7. Keep HTTPS termination at the trusted ingress, redirect HTTP to HTTPS there, and preserve the original client address through the provider's documented forwarding mechanism.
8. Configure edge/WAF rate limits and request/body-size limits in addition to the application's database-backed rate limits.

Uvicorn's proxy-header trust setting is an infrastructure configuration. The correct value depends on the selected hosting provider and cannot be safely guessed from the repository.

## Verification before enabling public intake

Use synthetic requests only.

- Confirm a request through the public ingress records/rate-limits against the actual client address, not the proxy address.
- Send a request with a forged X-Forwarded-For header directly to the application service from an untrusted network. Confirm Uvicorn ignores it.
- Confirm the application service is not publicly reachable around the ingress.
- Confirm repeated login and public-intake requests from one client are throttled, while separate clients are not incorrectly collapsed into one shared proxy bucket.
- Confirm edge/WAF limits trigger before expensive application/database work.
- Confirm proxy and application logs do not retain unnecessary beneficiary form contents or raw sensitive payloads.

Record the provider, ingress architecture, trusted IP ranges/source, configuration change, test date, tester, and evidence in the deployment record. Revalidate whenever the hosting provider changes proxy ranges or network topology.

## Release gate

Do not enable public beneficiary intake for real submissions until trusted proxy behavior, edge controls, and abuse monitoring have been tested in the actual hosting environment. Keep using fictional data until the P0 security and privacy gates are closed.
