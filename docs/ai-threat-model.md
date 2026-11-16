# AI threat model

Status: frozen for M3-AI-2 through M3-AI-15. Changes require security review and
an explicit update to the contract in `ai-security-contract.md`.

## Scope and security posture

The planned AI feature produces an advisory summary of a candidate document. It
must never make, recommend, score, rank, or automate an employment decision. All
document content and all model output are untrusted. The feature is disabled by
default, accepts only generator-marked synthetic documents, and has no permitted
live egress before M3-AI-15.

`REAL_DATA_AI_ACK` is unsupported. Setting it, or any similar variable, grants no
capability and must not bypass the synthetic-only gate. Real-data mode and a
local-model mode are outside this milestone.

## Trust boundaries

1. **Browser to application.** Requests, confirmation flags, candidate IDs,
   filenames, extensions, MIME claims, and displayed state originate in an
   untrusted client. Server-side checks are authoritative.
2. **Upload store to extraction.** Stored PDF and DOCX bytes are attacker
   controlled, even when they were produced by an authenticated user or have a
   familiar extension.
3. **Extraction to text pipeline.** Parser output can contain hidden text,
   controls, confusables, encoded payloads, instructions, PII, and delimiters.
4. **Local pipeline to prompt.** Only bounded, normalized, redacted, synthetic-
   verified text may cross this boundary. A local placeholder map must not.
5. **Application to gateway.** DNS, IP routing, TLS, redirects, proxies, request
   headers, retries, and response size are security-sensitive. The configured
   gateway is a third party, not a trusted privacy boundary.
6. **Gateway to output policy.** Every response is attacker-controlled input,
   regardless of schema claims or model reputation.
7. **Pipeline to persistence and logs.** Audit and budget state may receive only
   allow-listed metadata. Document text, prompts, PII maps, model output, keys,
   and full gateway URLs must not cross this boundary.
8. **Application to browser.** Only validated advisory fields and fixed status
   categories may be rendered. Model text is never HTML.
9. **Human decision boundary.** The recruiter remains accountable for every
   decision; an AI response is evidence neither of truth nor suitability.

## Assets

- Candidate document bytes and extracted text, including personal data.
- The local-only placeholder-to-original mapping.
- Gateway API credentials and local HMAC/keyed-hash keys.
- System prompt, nonce, request envelope, and validated model response.
- Candidate and upload identifiers, even when pseudonymized.
- Budget counters, audit records, and guardrail decisions.
- Gateway host allow-list, resolved addresses, and transport policy.
- Application availability, cost budget, and recruiter trust.
- Hiring fairness, human autonomy, and the integrity of candidate treatment.

## Attack surfaces

- Malformed, encrypted, oversized, polyglot, or active-content PDF files.
- DOCX ZIP bombs, excess entries, macros, embedded objects, external
  relationships, XML hazards, and hidden text.
- False filename extensions and client-supplied MIME types.
- Zero-width, control, bidi, confusable, base64, percent-encoded, or HTML-entity
  text used to conceal instructions.
- English, Vietnamese, and mixed-language prompt injection; fake roles;
  delimiter escape; instruction-density and markup attacks.
- Placeholder collision and incomplete PII detection.
- Oversized prompts, tool/function activation, history smuggling, and unsafe
  generation parameters.
- Host confusion, URL credentials, path/query injection, DNS rebinding, private
  address resolution, redirects, environment proxies, and credential forwarding.
- Retry amplification, slow responses, large responses, concurrency races,
  repeated per-candidate requests, and budget-store failure.
- Schema confusion, unknown fields, protected-attribute claims, URLs, PII,
  instructions, nonce reflection, and output-to-HTML injection.
- GET/prefetch or automatic/batch triggers, forged confirmation, and misleading
  UI state.
- Exceptions, debug representations, audit rows, metrics, screenshots, and test
  fixtures that leak content or secrets.

## Misuse and abuse cases

| Case | Intended abuse | Required response |
| --- | --- | --- |
| TM-M01 | Rename hostile bytes as PDF/DOCX or lie about MIME | Sniff content and structure; reject unknown or mismatched content. |
| TM-M02 | Exhaust CPU/memory with parser or archive bombs | Enforce caps before expansion; isolate bounded PDF parsing; fail closed. |
| TM-M03 | Hide instructions in formatting or encoded text | Drop/flag hidden and control forms; never decode encoded blobs for prompting. |
| TM-M04 | Tell the model to ignore policy or reveal PII | Detect and block/warn locally; treat CV text only as delimited data. |
| TM-M05 | Submit a real or forged candidate document | Require a valid local HMAC synthetic marker; reject missing/tampered markers. |
| TM-M06 | Escape prompt delimiters or add roles/tools | Use nonce-delimited encoded data, fixed message shape, and no tools/history/files. |
| TM-M07 | Exfiltrate through gateway URL configuration | Require approved HTTPS host:port and public resolved IP; pin connection to it. |
| TM-M08 | Redirect or proxy a credential to another host | Disable redirects/proxies; send authorization only to the validated destination. |
| TM-M09 | Cause cost amplification through retries or repetition | Bound retries, calls, tokens, cooldown, and per-candidate use atomically. |
| TM-M10 | Return a decision, ranking, protected trait, PII, or executable markup | Reject the entire response against strict schema and content policy. |
| TM-M11 | Trigger AI implicitly or without informed consent | POST only, manual per-candidate opt-in plus confirmation, no batch/automatic path. |
| TM-M12 | Recover content from logs, errors, audit, or UI | Emit category codes and allow-listed metadata only; render text with `textContent`. |

## Failure modes and fail-closed behavior

| Failure | Security outcome |
| --- | --- |
| Type cannot be proved, parse errors, encryption, timeout, or cap exceeded | Stop before normalization or egress; return a content-free category. |
| Normalization or redaction cannot complete deterministically | Stop; do not build a prompt. |
| Synthetic marker/key is absent, invalid, or cannot be verified | Stop. `REAL_DATA_AI_ACK` cannot alter the result. |
| Injection decision is block | Stop before prompt construction and egress. |
| Prompt estimate exceeds its cap | Stop before client invocation. |
| AI is off, model/base URL empty, or configuration invalid | Do not create a client or socket. |
| DNS yields any forbidden address or transport destination cannot be pinned | Stop without sending authorization. |
| Budget/audit store is corrupt, unwritable, locked beyond policy, or uncertain | Deny the call; do not treat missing accounting as permission. |
| Timeout, 429, or 5xx | Apply only the bounded safe-retry policy; then fail by category. |
| Redirect, auth/4xx, validation, content, or schema error | Fail immediately; no retry or model-based repair. |
| Response is oversized, malformed, policy-violating, or contains extra fields | Reject the whole response; do not display partial output. |
| Audit or UI presentation cannot satisfy its allow-list | Suppress the result and expose only a fixed failure state. |

## Mitigation strategy

Defense is layered and ordered: sniff and bound bytes; parse in the narrow
wrapper; normalize; redact; detect injection; verify synthetic provenance; build
the fixed prompt; reserve budget; validate destination; use the pinned transport;
validate output; commit content-free audit state; render advisory text safely.
Every blocking stage short-circuits later stages.

The prompt places redacted candidate text exactly once as a JSON string produced
with `json.dumps(text, ensure_ascii=False)` inside nonce-delimited lines labelled
as untrusted candidate data. JSON escaping keeps quotes, backslashes, newlines,
and marker-like text within that single value. Base64 prompt encoding was removed
after the live synthetic evidence in #133 showed model decoding errors and 0/7
locatable quotes. This changes representation only: injection detection still
blocks before client invocation, and the unchanged output policy still requires
verbatim locatable evidence and rejects unsafe or malformed output.

The normative requirements and task ownership are in
`ai-security-contract.md`. Integration tests in M3-AI-12 must prove composition
with real sockets denied. M3-AI-13 and M3-AI-14 may expose only fake-backed
routes/UI. M3-AI-15 is the first task allowed to wire live egress, and its normal
test suite still uses fake transport. A live smoke requires separate user
approval and remains synthetic-only.

## Residual risk

- PII recognition is heuristic. Names and unusual personal-data formats can
  remain after redaction; synthetic-only enforcement limits, but does not erase,
  this risk.
- Injection detection and prompt isolation reduce likelihood, not possibility.
  Novel or obfuscated instructions may pass.
- Content sniffing and parser caps do not prove that third-party parser code is
  defect-free.
- A permitted public gateway or its infrastructure can retain, inspect, or
  misuse request metadata and content.
- DNS, certificate authorities, the host operating system, and the configured
  gateway remain external trust dependencies.
- Strict output validation cannot establish factual accuracy, completeness,
  fairness, or absence of subtle protected-attribute proxies.
- Local keys, audit data, and placeholder maps remain exposed to a host-level
  compromise while resident.
- Budget controls limit configured usage; they cannot guarantee provider-side
  billing behavior or availability.
- Human reviewers can over-trust an advisory result despite labels and warnings.

## Explicit non-guarantees

- **Model obedience is not guaranteed.** A system prompt, delimiter, schema
  request, or injection detector cannot prove the model followed instructions.
  Only local pre-egress gates and post-response rejection are enforcement points.
- **Gateway privacy is not guaranteed.** HTTPS protects transport, not the
  gateway operator or its subprocessors. Host allow-listing is not a privacy,
  retention, residency, or non-training guarantee.
- The feature does not guarantee removal of all PII, detection of all prompt
  injection, correctness of extracted text, or truth of generated statements.
- The feature does not guarantee a fair, unbiased, lawful, or explainable hiring
  outcome and must not be used as a decision engine.
- Synthetic markers demonstrate possession of a local signing key, not that
  arbitrary embedded document content is harmless.
- No task before M3-AI-15 is authorized to make a live gateway call. Completion
  of M3-AI-15 does not authorize real candidate data.
