# Local intake triage and resource matching

## What the feature does

Harborlight provides two local, rules-based decision-support endpoints:

- \`POST /api/ai/triage\` suggests a need category and urgency from a staff-entered description, extracts a household size when it matches a supported phrase, and identifies missing intake details.
- \`GET /api/ai/resource-matches/{request_id}\` ranks available inventory items against the request's need category and reports the matching signals, on-hand stock, reserved stock, and available stock.

The browser intake form can prefill suggested need and urgency, and the request workflow displays ranked resource candidates. Staff must confirm every suggestion and choose the quantity to reserve.

## Safety boundaries

- The current implementation is local deterministic rules, not a connected generative AI service. It does not transmit request narratives or beneficiary data to Anthropic or another external provider.
- The score is a heuristic ranking signal, not a calibrated probability or confidence estimate.
- The system does not determine eligibility, entitlement, medical suitability, dietary suitability, or service availability.
- Urgency detection is a prompt for expedited staff review, not emergency response. Staff must follow the organization's safeguarding and emergency escalation procedures.
- A resource match is not a reservation. Inventory is reserved only through the existing explicit staff action, which checks remaining available quantity.
- Matching is read-only. It does not create records, reserve stock, or change case status.
- Referral and unsupported needs return no inventory match rather than forcing a potentially unsuitable item.
- Use fictional records in development and testing. Do not process real beneficiary information until the organization's privacy/legal review and independent security review are complete.

## Supported local categories

The initial rules recognize food assistance, hygiene supplies, clothing, housing support, utility assistance, and employment support. Resource matching is limited to inventory-backed food, hygiene, and clothing categories. Other needs should be routed through the organization's approved referral process.

The classifier uses explicit keyword signals. It may miss synonyms, misunderstand context, or flag a term that is not the applicant's actual need. Staff must review the original intake with the applicant before accepting the suggested values.

## API examples

\`\`\`http
POST /api/ai/triage
Content-Type: application/json

{"text":"Our family of 4 has no food tonight. Please text us."}
\`\`\`

The response includes \`need\`, \`urgency\`, optional \`household_size\`, \`missing_information\`, matched keyword signals, a heuristic score, and a mandatory staff-review indicator. The original narrative is not copied into the response.

\`\`\`http
GET /api/ai/resource-matches/123
\`\`\`

The response includes ranked candidate items with available quantity and a short rationale. It does not write to inventory.

## Future provider integration

\`AI_MODE=local\` remains the safe default. The presence of an Anthropic API key in environment configuration does not activate external processing. Any future external model integration must be separately implemented and gated by documented organizational approval, vendor/privacy review, appropriate data minimization, and explicit operational controls. Until those controls are complete, keep AI processing local.
