# Security and product audit — 8 Dec 2026

Scope: FastAPI routers under `backend/`, the static site Vercel serves (`index.html`, `generate_site.py`, `vercel.json`), and the React client under `frontend/src/`. This is a code review. It is not a live penetration test and it does not include exploit payloads.

The 29 Sep 2026 backend readiness report scored whether components exist. This review scores whether a stranger can break, spoof, or read the product.

## Repairs applied — 9 Dec 2026

- The landing script parses again. `generate_site.py` emits the same `escapeJsInHtmlAttr` function as `index.html`.
- Upload status, rejection text, and toasts are built with `textContent`. The page no longer claims a fixed clause count.
- The React client reads `document_id`, `pages`, and `chunks`. A failed upload is a failure.
- Document reads and deletes require the same session. Sample policy ids cannot be deleted. Query history is filtered to that session, capped at 50, and dropped after `SESSION_TTL`.
- PDF extraction rejects more than 80 pages or 1,500,000 characters and runs off the request thread. Upload, query, and estimate are limited to 30 calls a minute per session.
- Room penalties, cataract caps, PED months, and senior co-pay come from each policy's `calc` object. Bills outside 1 to 5 crore are rejected. HDFC's `calc.ped_waiting_months` remains 24 so the parity vectors stay exact; the display string still says 36 months.
- Uploaded clause text is redacted before it is stored. CORS includes the Vercel origin and the Vite dev origin. API responses send `nosniff`, `DENY` framing, and a narrow content security policy. OpenAPI is hidden when `APP_ENV=production`.

Still open: Postgres persistence for uploads and history, and a content security policy strict enough to block inline scripts. The landing page still uses inline handlers.

## Verdict

The review below found two critical issues, four high, and four medium. The repairs section above is the current state. The table is the original finding list.

## Findings

| Severity | Finding | Where | What happens |
|---|---|---|---|
| Critical | Live page script is dead | `index.html` | `escapeJsInHtmlAttr` contains a real newline inside a regular expression. `node --check` reports `SyntaxError: Invalid regular expression`. The only inline script never runs. `generate_site.py` still has a valid copy of the function. |
| Critical | Documents are not session-scoped | `backend/api/documents.py`, `backend/api/deps.py` | Upload records a session id. GET and DELETE ignore it. The session header is optional and defaults to `default-session`. DELETE also clears in-memory chunks, including preloaded ids `star`, `royal`, and `hdfc`. |
| High | HTML injection on upload and toast | `index.html`, `generate_site.py` | The upload zone writes the raw file name and the rejection reason with `innerHTML`. The subscription toast does the same with the email. Chat answers go through `escapeHtml`. These three paths do not. The bug is latent while the script fails to parse. |
| High | Upload success is fabricated | `index.html`, `frontend/src/services/api/uploadService.ts` | The landing page waits 1.6s and shows “42 Clauses extracted” without sending the file. The React client expects `id`. The API returns `document_id`, so a real 201 still falls through to a fake “86 clauses indexed” message. |
| High | Query history is global | `backend/api/query.py` | One process-wide list. `GET /api/query/history` returns the last 50 questions to any caller. `get_session_id` is imported and unused. No login, no rate limit, no cap on the stored list. |
| High | Untrusted PDF parse on the request thread | `backend/services/pdf_service.py`, `backend/api/documents.py` | `%PDF-` and 10 MB checks exist. No page cap, no extracted-text cap, no worker. PyMuPDF and pdfplumber run inline. |
| Medium | PII redaction stops at embeddings | `backend/utils/pii.py`, `backend/services/pipeline.py` | Stored clause text and evidence citations stay verbatim. Addresses, dates of birth, and unlabeled names are not covered. |
| Medium | Insurer math is hardcoded | `backend/services/rule_engine.py` | Cataract caps, senior co-pay, and room penalties branch on `policy_id == "star"` or `"royal"`. HDFC skips those caps. `cost` has no bounds. Rupee conversion goes through `float`. |
| Medium | Groq path is unwired | `backend/services/llm_service.py`, `backend/api/query.py` | Query always uses the keyword template. `generate_grounded_answer` is never called. Wiring it later would concatenate the user question and clauses into one prompt with no spend cap and no check that the answer stays inside the retrieved text. |
| Medium | Production config does not match the app | `backend/core/config.py`, `vercel.json`, `backend/db/database.py` | CORS omits `https://insurix-nine.vercel.app`. `SESSION_TTL` is never enforced. `.env.example` sets `SESSION_TTL_SECONDS`, which Settings does not read. Postgres models exist; uploads and history live in process memory. `vercel.json` sets no CSP, `X-Content-Type-Options`, or frame denial. OpenAPI stays mounted. |

## Controls that already hold

- PDF uploads must start with `%PDF-` and stay under 10 MB.
- Chat answers, evidence quotes, and missing-info lines go through `escapeHtml`. The user’s own bubble uses `textContent`.
- Ledger amounts are integer rupees, covered by the parity suite.
- Embeddings scrub email, phone, PAN, and Aadhaar.
- No API key is committed. `backend/.env.example` leaves `GROQ_API_KEY` empty.
- The React tree does not assign `innerHTML`.

## What to add, in order

1. Restore the landing script from the valid function in `generate_site.py`. Stop writing file names, rejection reasons, and emails into HTML. Use `textContent` for toasts.
2. Make upload honest. Read `document_id`, pages, chunks, and the degraded flag. Remove the timed “42 clauses” and “86 clauses” copy.
3. Bind documents and history to a signed session. Check it on GET, DELETE, and history. Refuse deletes of sample policy ids. Expire rows with the TTL config already declares.
4. Cap PDF work: max pages, max extracted characters, parse off the event loop, rate-limit upload and query.
5. Read sub-limits, co-pay, and waiting clocks from the policy record. Remove the `star` and `royal` branches from the generic engine. Reject non-positive and unbounded `cost`.
6. Redact before storage and before citations, not only before embedding. Do not put raw questions in a shared log.
7. Persist uploads and history in Postgres and serve retrieval from that store. The tables and hybrid search already exist.
8. Add the Vercel origin to CORS. Add CSP, `nosniff`, and frame denial. Hide `/docs` outside development.

After those, the open product work is still real OCR for scanned policies, hospital tariff comparison, and a golden question set per sample policy (expected verdict, payable rupees, citation page).
