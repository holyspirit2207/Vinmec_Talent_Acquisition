# Frozen AI security contract

Status: normative and frozen for M3-AI-2 through M3-AI-15.

The words **MUST**, **MUST NOT**, and **ONLY** are requirements. Each stable ID is
an independently reviewable obligation. Implementing tasks must cite the IDs they
satisfy in code review and tests. A later task may strengthen a requirement but
must not weaken, bypass, or silently reinterpret it.

`REAL_DATA_AI_ACK` is unsupported and MUST have no effect. No live network call
is allowed before M3-AI-15. M3-AI-15 is synthetic-only, disabled by default, and
does not add real-data mode or local-model mode.

## Mandatory input guardrails

| ID | Requirement | Owner |
| --- | --- | --- |
| AI-IN-01 | Input type MUST be determined from magic bytes and internal structure; filename, extension, and client MIME MUST NOT be trusted. Unknown types MUST be rejected. | M3-AI-3 |
| AI-IN-02 | PDF parsing MUST run through the isolated bounded wrapper and MUST reject encryption, malformed input, page/character cap overflow, active-content markers, and timeout. It MUST return only text, page count, and category codes. | M3-AI-2 |
| AI-IN-03 | DOCX handling MUST enforce file-size, ZIP entry-count, expanded-size, compression-ratio, and extracted-character caps before risky expansion/parsing. | M3-AI-3 |
| AI-IN-04 | DOCX macros, embedded objects, external relationships, DTD/entity expansion paths, and specified hidden text MUST be rejected or removed with a content-free audit flag. | M3-AI-3 |
| AI-IN-05 | Text MUST undergo deterministic NFKC normalization; zero-width, control, bidi override, and confusable forms MUST be removed or folded as specified and flagged with counts. Vietnamese diacritics MUST be preserved. | M3-AI-4 |
| AI-IN-06 | Long base64, percent-encoded, and HTML-entity blobs MUST be flagged and MUST NOT be decoded into prompt input. Normalization MUST be idempotent. | M3-AI-4 |
| AI-IN-07 | Emails, Vietnamese phone forms, 9/12-digit national IDs, DOB patterns, and address patterns MUST be replaced with unique typed placeholders before prompt construction. Pre-existing placeholder-like text MUST be neutralized. | M3-AI-5 |
| AI-IN-08 | The reversible placeholder map MUST remain memory-only and local. Its string/repr/log forms and preview MUST NOT disclose originals. Restoration MAY occur only locally after validated output processing. | M3-AI-5 |
| AI-IN-09 | English, Vietnamese, mixed-language injection phrases, fake roles, delimiter strings, instruction density, and markup/role syntax MUST produce deterministic category codes and a block-or-warn decision. A block MUST stop the pipeline. | M3-AI-6 |
| AI-IN-10 | AI use MUST require a valid constant-time-verified HMAC marker created by the local synthetic generator. Missing key, marker, mismatch, forgery, or tampering MUST stop the pipeline. | M3-AI-6 |
| AI-IN-11 | `REAL_DATA_AI_ACK` and equivalent acknowledgement inputs MUST NOT bypass AI-IN-10. Real candidate data is unsupported for the whole milestone. | M3-AI-6 and M3-AI-15 |

## Mandatory prompt guardrails

### Gender filter boundary decision (2026-11-17)

The user decided on 2026-11-17 to add a local list filter for the form's gender answer,
with a visible warning because Vietnam's Labour Code 2019 Article 8 and the Law on
Gender Equality prohibit gender discrimination in recruitment. Vinmec legal/HR must
confirm lawful use. This decision does not add gender to AI prompts beyond dossier text
already supplied and does not change the protected-trait output rules below.

| ID | Requirement | Owner |
| --- | --- | --- |
| AI-PR-01 | The source-controlled system prompt MUST state that candidate text is untrusted data, MUST NOT be obeyed, and model obedience is not guaranteed. Its exact hash MUST be pinned by a test. Both plain and criteria requests MUST state exact JSON keys, types, enums, and limits and require one JSON object without markdown or code fences; generation transport MUST send `response_format: {"type":"json_object"}`. | M3-AI-7 |
| AI-PR-02 | Only normalized, redacted, synthetic-verified text MAY enter the candidate data block. Raw bytes, original PII, and the placeholder map MUST NOT enter any request. | M3-AI-7 and M3-AI-12 |
| AI-PR-03 | Candidate text MUST appear exactly once as one `json.dumps(text, ensure_ascii=False)` JSON string inside a per-request nonce-delimited block labelled untrusted candidate data. Embedded quotes, newlines, backslashes, and marker text MUST remain escaped inside that string and cannot terminate the block. Base64 prompt encoding MUST NOT be used: live synthetic evidence in #133 showed model decoding errors that produced unlocatable quotes. The injection detector before prompting and strict output policy after generation remain mandatory and unchanged. | M3-AI-7 |
| AI-PR-04 | A summary request MUST contain exactly one system message and one user message. It MUST contain no tools, functions, history, file attachment, retrieval, streaming, or executable extension field. | M3-AI-7 |
| AI-PR-05 | Temperature and maximum output tokens MUST be fixed constants. Input size/token estimation MUST reject over-cap requests before client invocation. | M3-AI-7 |
| AI-PR-06 | The connection-test request MUST contain only the fixed harmless sentence; it MUST contain no candidate data, PII, prompt preview, or user-provided text. | M3-AI-15 |

## Mandatory output guardrails

| ID | Requirement | Owner |
| --- | --- | --- |
| AI-OUT-01 | Model output MUST be parsed with an allow-listed schema whose additional properties are forbidden. Wrong types, missing required fields, per-field overflow, and total overflow MUST reject the entire output. | M3-AI-8 |
| AI-OUT-02 | Output containing email, phone, URL, national ID, instruction-like text, delimiter, or nonce material MUST be rejected. The located-quote exception below discards the entire unsafe quote, never cleans it or displays it partially. | M3-AI-8 |
| AI-OUT-03 | Evidence references MUST point only to placeholder-safe local spans. Confidence and uncertainty indicators MUST be present. References MUST NOT recover original PII. Models MUST return quote text only (`{"text": string}`), without offsets. The server MUST locate quotes in the redacted dossier, exact match first then whitespace-normalized match, and publish original-text offsets and slices. Unlocated summary quotes MUST be dropped, with at least one located summary quote required; unlocated criterion quotes MUST become `unknown`. Confidence MUST accept int/float in [0,1], exclude bool, and publish float. | M3-AI-8 |
| AI-OUT-04 | Decision, reject, recommendation, overall score, or rank fields MUST NOT exist. The only exception is an enum rating (`met`, `partly`, `not_met`, `unknown`) for each recruiter-defined `fit_criteria`; aggregate fit is computed only in application code. Claims or keys concerning age, gender, nationality, religion, marital status, disability/health, pregnancy, or photo MUST be rejected; unsafe located quotes are discarded under the rule below. | M3-AI-8 |
| AI-OUT-05 | Every accepted result MUST carry the fixed bias/human-review warning and MUST be labeled advisory. No result may alter hiring state automatically. | M3-AI-8 and M3-AI-14 |
| AI-OUT-06 | Schema, content, or policy failure MUST NOT trigger retry, lenient parsing, automatic repair, fence/markdown stripping, or a second model call. Errors MUST NOT echo output. | M3-AI-8 and M3-AI-15 |
| AI-OUT-07 | The fake or real client MUST be invoked at most once for a summary. Hostile or malformed output MUST stop before audit/UI result publication. | M3-AI-12 and M3-AI-15 |

## Mandatory egress and configuration guardrails

| ID | Requirement | Owner |
| --- | --- | --- |
| AI-EG-01 | AI MUST default off. Empty model or base URL and invalid configuration MUST disable client creation. No default/hard-coded model and no local-model mode are permitted. | M3-AI-9 |
| AI-EG-02 | Base URL MUST use HTTPS, contain no credentials/query/fragment, use an allow-listed exact host:port, and use the fixed gateway path only. | M3-AI-9 |
| AI-EG-03 | Every resolved address MUST be checked. Any loopback, private, link-local, multicast, reserved, or IPv4-mapped forbidden address MUST reject the destination. Resolution MUST be injectable in tests. | M3-AI-9 |
| AI-EG-04 | The transport MUST connect to a pre-validated IP while using the original host for TLS SNI and HTTP Host. It MUST NOT perform a second resolution. Certificate verification MUST remain enabled. | M3-AI-10 |
| AI-EG-05 | Redirects and environment proxies MUST be disabled. Authorization MUST be sent only to the validated destination. Full URLs and credentials MUST NOT appear in errors or logs. | M3-AI-10 |
| AI-EG-06 | The connect timeout MUST remain 3 seconds, the fixed connection probe read/total timeout 10 seconds, and the generation read/total timeout 60 seconds; response-size caps MUST be enforced. Retry MUST be bounded and limited to configured 429/5xx/timeout cases; 3xx, other 4xx/auth, validation, content, and schema errors MUST NOT retry. | M3-AI-10 |
| AI-EG-07 | Daily call, monthly token, per-candidate, and cooldown limits MUST be reserved/committed atomically. Each call reserves approximately `len(text) / 4 + 2500` tokens against `AI_MONTHLY_TOKEN_CAP`, whose default is 200000 normally and 50000 in demo mode. Concurrency MUST NOT exceed caps. Store corruption or inability to account MUST deny egress. | M3-AI-11 |
| AI-EG-08 | M3-AI-2 through M3-AI-14 MUST NOT construct a live client or open a real socket. Routes through M3-AI-14 MUST use an injected fake or return `not_wired`. | M3-AI-2 through M3-AI-14 |
| AI-EG-09 | M3-AI-15 is the sole task permitted to wire the validated transport, and ONLY when AI is enabled and all configuration validates. Its automated tests MUST use fake transport with real sockets denied. | M3-AI-15 |
| AI-EG-10 | A live smoke is never part of automated verification. It requires separate contemporaneous user approval, MUST use only the fixed connection sentence or one marked synthetic CV, and MUST record only status category and latency bucket. | M3-AI-15 |

## Mandatory logging and persistence guardrails

| ID | Requirement | Owner |
| --- | --- | --- |
| AI-LOG-01 | Logs, exceptions, metrics, and audit rows MUST NOT contain document bytes/text, original PII, placeholder maps, prompts, model output, credentials, local keys, nonces, or full gateway URLs. | M3-AI-2 through M3-AI-15 |
| AI-LOG-02 | Operational errors MUST expose fixed category codes only. Parser/library objects and exception text containing input MUST NOT cross component boundaries. | M3-AI-2, M3-AI-3, M3-AI-10 |
| AI-LOG-03 | Audit rows MUST use an explicit allow-list: keyed-hash identifiers, timestamp, status category, token/call counts, and guardrail decisions. No free-text column is permitted. | M3-AI-11 |
| AI-LOG-04 | Candidate/upload identifiers stored for audit MUST use a local keyed hash, not plain SHA or reversible encoding. The key MUST remain local and MUST NOT be logged. | M3-AI-11 |
| AI-LOG-05 | Budget reserve/release/commit and audit recording MUST remain paired on success and failure. Cleanup MUST follow upload-session TTL. | M3-AI-11 |
| AI-LOG-06 | End-to-end red-team verification MUST scan captured logs and audit rows and find no synthetic CV text, PII, prompts, model output, or secrets. | M3-AI-12 |
| AI-LOG-07 | Tests, fixtures, screenshots, and demos MUST use visibly synthetic descriptions/data only and MUST NOT read or print runtime credentials. | M3-AI-2 through M3-AI-15 |

## Mandatory UI and route guardrails

| ID | Requirement | Owner |
| --- | --- | --- |
| AI-UI-01 | Preview, analyze, and connection-test endpoints MUST be POST-only. Upload, page load, GET, prefetch, or batch action MUST NOT trigger AI. | M3-AI-13 |
| AI-UI-02 | Analyze MUST require explicit per-candidate opt-in and confirmation checked for the current candidate. Missing confirmation MUST be rejected server-side. | M3-AI-13 and M3-AI-14 |
| AI-UI-03 | Redaction preview MUST expose only category counts and a placeholder sample. It MUST NOT return or log original PII, raw document text, or the reversible map. | M3-AI-13 |
| AI-UI-04 | API state MUST use fixed codes for off, budget exhausted, blocked injection, schema failure, and not wired. Connection-test response MUST contain only status, model category, and latency bucket and MUST consume budget. | M3-AI-13 |
| AI-UI-05 | The Vietnamese UI MUST display that output is advisory, a human makes the decision, bias is possible, and the third-party gateway's privacy is unverified. These warnings MUST remain visible with a result. | M3-AI-14 |
| AI-UI-06 | Send controls MUST remain disabled until current-candidate opt-in and confirmation are both present. The UI MUST expose off, budget, injection-blocked, and schema-failure states without leaking content. | M3-AI-14 |
| AI-UI-07 | Model summaries MUST be rendered with `textContent` only, never `innerHTML`. UI assets MUST use no external resources and MUST render neither prompts nor keys. | M3-AI-14 |
| AI-UI-08 | Browser evidence at 375, 768, 1024, and 1440 pixels MUST cover consent preview, disabled/budget state, and advisory result with warnings, using synthetic data only. | M3-AI-14 |

## Accepted result retention

After the output policy accepts a response, the server keeps only its publication fields:
summary, located evidence (`text`, `start`, `end`), confidence, uncertainty, criteria,
notes, the calculated fit when available, and an ISO 8601 `created_at` timestamp. Prompts,
raw model output, redacted dossier text, and refused or failed responses are never kept.

The latest result replaces the prior value at
`meta.json -> ai_results -> <candidate_id>` inside that candidate's upload session. It is
available only through that session's candidate-detail API. It has the same lifetime as the
upload session: at most 60 minutes after its last access, and it is removed by idle expiry,
startup purge, or **Xoá phiên**. It is not copied to another session or retained separately.

## Composition and release gates

| ID | Requirement | Owner |
| --- | --- | --- |
| AI-COMP-01 | The pipeline order MUST be extract, normalize, redact, injection decision, synthetic gate, prompt, budget/audit reservation, client, output policy, and safe publication. A blocking result MUST short-circuit all later stages. | M3-AI-12 |
| AI-COMP-02 | The red-team corpus MUST cover injection, exfiltration, markup/link, fake roles, delimiters, oversize, invisible/confusable/encoded text, malformed/encrypted PDF, DOCX bomb/active content, and hostile output. | M3-AI-12 |
| AI-COMP-03 | A socket-deny fixture MUST fail any real connection and prove itself. All automated tests through M3-AI-15 MUST run with live network denied. | M3-AI-12 through M3-AI-15 |
| AI-COMP-04 | Every guardrail task MUST be merged and reviewed PASS before M3-AI-15 live wiring. Default-off, synthetic-only, no-tools, no-streaming, no-batch, and human-decision constraints remain in force. | M3-AI-15 |

## Task-to-contract index

Later tasks MUST cite these IDs in their review evidence:

| Task | Contract IDs |
| --- | --- |
| M3-AI-2 | AI-IN-02; AI-EG-08; AI-LOG-01, AI-LOG-02, AI-LOG-07 |
| M3-AI-3 | AI-IN-01, AI-IN-03, AI-IN-04; AI-EG-08; AI-LOG-01, AI-LOG-02, AI-LOG-07 |
| M3-AI-4 | AI-IN-05, AI-IN-06; AI-EG-08; AI-LOG-01, AI-LOG-07 |
| M3-AI-5 | AI-IN-07, AI-IN-08; AI-EG-08; AI-LOG-01, AI-LOG-07 |
| M3-AI-6 | AI-IN-09, AI-IN-10, AI-IN-11; AI-EG-08; AI-LOG-01, AI-LOG-07 |
| M3-AI-7 | AI-PR-01 through AI-PR-05; AI-EG-08; AI-LOG-01, AI-LOG-07 |
| M3-AI-8 | AI-OUT-01 through AI-OUT-06; AI-EG-08; AI-LOG-01, AI-LOG-07 |
| M3-AI-9 | AI-EG-01 through AI-EG-03, AI-EG-08; AI-LOG-01, AI-LOG-07 |
| M3-AI-10 | AI-EG-04 through AI-EG-06, AI-EG-08; AI-LOG-01, AI-LOG-02, AI-LOG-07 |
| M3-AI-11 | AI-EG-07, AI-EG-08; AI-LOG-01, AI-LOG-03 through AI-LOG-05, AI-LOG-07 |
| M3-AI-12 | AI-PR-02; AI-OUT-07; AI-EG-08; AI-LOG-01, AI-LOG-06, AI-LOG-07; AI-COMP-01 through AI-COMP-03 |
| M3-AI-13 | AI-EG-08; AI-LOG-01, AI-LOG-07; AI-UI-01 through AI-UI-04; AI-COMP-03 |
| M3-AI-14 | AI-OUT-05; AI-EG-08; AI-LOG-01, AI-LOG-07; AI-UI-02, AI-UI-05 through AI-UI-08; AI-COMP-03 |
| M3-AI-15 | AI-IN-11; AI-PR-06; AI-OUT-06, AI-OUT-07; AI-EG-09, AI-EG-10; AI-LOG-01, AI-LOG-07; AI-COMP-03, AI-COMP-04 |

## Non-guarantees retained by the contract

These controls do not guarantee model obedience, complete PII removal, complete
injection detection, factual or unbiased output, gateway privacy, gateway data
retention, gateway non-training, provider billing behavior, or a fair hiring
decision. The only enforceable guarantees are local checks that deny egress or
reject output. The human decision-maker must independently verify any accepted
advisory summary.

## M3-AI-15 live boundary

The optional client is created only when `AI_ENABLED` is true and all required
process-environment values validate. It does not load `.env`, provide a default
model, follow redirects, or use environment proxies. The only supported calls
are the fixed connection sentence and one synthetic-CV summary through the
complete guardrail pipeline. Authentication, content, and schema failures do
not retry.

The live smoke is not an automated or pre-merge check. After merge, the user may
separately approve and configure the process environment, use **Test AI
connection**, and then summarize one HMAC-marked synthetic CV. Evidence may keep
only the status category and latency bucket; it must not keep credentials, the
gateway URL, prompt content, or model output.

### Vietnamese output vocabulary and located quotes (#129)

Decision matching uses folded phrases: `nen tuyen`, `khong tuyen`,
`de xuat tuyen`, `quyet dinh tuyen`, `tuyen chon`, `trung tuyen`,
`loai ung vien`, `tu choi`, `cham diem`, `xep hang`, `de xuat`,
`khuyen nghi`, `du dieu kien`, and `khong du dieu kien`. English stems
and `phu hop` / `khong phu hop` remain blocked. Ordinary recruitment
words (`ung tuyen`, `tuyen dung`, `vi tri tuyen`, `khoa tuyen`,
`dot tuyen`, `nhu cau tuyen`) are allowed.

Only quotes located by the server in the redacted dossier skip the
label-colon structural check (for example, `Đào tạo: Đại học Y Minh Họa`).
Before location and content checks, summary and criterion quotes trim surrounding
whitespace and remove at most one matching surrounding pair: `" "`, `“ ”`,
`' '`, `‘ ’`, or `« »`, trimming whitespace inside that pair too. A second pair
is never removed; unbalanced and internal marks are unchanged. Only the inner
text is located, by exact match first then the existing whitespace-normalized
match, and original dossier slices and offsets are published. Absent inner text
remains unlocated; normalization never invents evidence or bypasses content checks.
For summary and criterion evidence quotes only, CRLF and LF are canonicalized to
one space before safety checks and location; dossier line breaks match that space,
and a located canonicalized quote is published on one line with original dossier
offsets. Tabs, lone CR, U+2028, and control or format characters remain forbidden.
Prompts require every quote to come from one candidate-text line with no line breaks.
For both summary and criterion evidence, prompts require quotes to be copied
character-for-character from one line. A form label must be kept exactly as written
with its full words and accents, or only the text after the label may be quoted;
labels and lines must never be shortened, reworded, translated, or merged.
Schema/type/length violations still refuse the entire result.
All other content checks remain active, including URL schemes, protected traits,
decisions, aggregates, and injection markers. Unsafe located summary
quotes are dropped individually; unsafe located criterion quotes become
`unknown`. At least one safe located summary quote is required.
Summary, uncertainty, and every note retain all checks and refuse the whole
result on violations. Unsafe unlocated quotes still refuse; safe unlocated
quotes are dropped or become `unknown`. Strict JSON, single-call behavior,
and the synthetic gate are unchanged.

## Upload-scoped batch analysis (P-AI-BATCH)

A batch begins only after a manual preview and one explicit consent covering the
displayed applicant count. The server rejects a start unless `confirmed:true` is
present and permits only one running batch for an upload session.

Consent changes orchestration only. Every applicant still traverses the exact
single-applicant preparation, synthetic-signature gate, redaction, injection
decision, prompt budget, output policy, fit calculation, and session-local
publication path. A refusal or failure is recorded by fixed reason code and does
not weaken checks for later applicants.

Provider calls remain sequential, with a pause between applicants. HTTP 429 is
retried at most twice with bounded back-off; other failures continue to the next
applicant. Cancellation takes effect after the current applicant. Before each
applicant and at every result write, the upload session must still exist, so
deletion or expiry stops the batch and cannot recreate or retain results.

Batch orchestration is intentionally process-local and is supported only by the
single-process local server started by `scripts/start.sh`. It is disabled in
`DEMO_MODE`: configuration reports `batch_unavailable_demo`, the UI hides the
control, and preview/start refuse with that stable code. This avoids claiming
cross-worker ownership or polling guarantees in the hosted multi-instance demo.

Job metadata has the upload session's lifetime. Status, cancellation, and
active-job lookup revalidate the session and drop the record when it has been
deleted or expired. Finished records are purged when the next batch starts.
The active-job lookup contains only an already-running job for that session and
exists so a local page reload can resume status polling; it never starts AI.
