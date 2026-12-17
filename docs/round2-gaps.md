# Round 2 audit: gaps against the serious-system bar

Audited on 2026-12-17: the code, the tests, the offline demo, the Docker run and the live demo.

## What already holds

- Structure-aware chunking of the two EUR-Lex texts, hybrid retrieval, and quotes checked in code before an answer is shown.
- Questions as jobs with idempotency keys, retries with backoff and an error queue. Tests cover the retry and the double submit.
- A review queue decided by code, an answer library that re-checks quotes, and a watch on EUR-Lex that sends stale answers back.
- A hash-chained audit log with `verify()`, and role checks in the service rather than only in the UI.
- An eval with a held-out split and a CI gate.

## Gaps, biggest first

1. **Only two fixed regulations.** A client buying a RAG platform brings their own policies, contracts and procedures. There is no way to ingest a document set, no collections, and no structure-aware chunking for anything that isn't EUR-Lex HTML.
2. **No access per team.** Every user sees every source. A contract or an HR procedure must only reach the teams allowed to read it, and retrieval has to enforce that rather than the UI.
3. **Auth is an `X-User` header.** There are no API keys, no key revocation and no rate limits. Anyone who can reach the API can act as anyone.
4. **No link between the law and the client's own documents.** When a provision changes, reviewed answers come back for review, but the policies that rely on that provision are never flagged. Nothing checks whether a policy actually meets an obligation, for example a breach-notification deadline longer than the GDPR allows.
5. **No inbound or outbound webhooks.** A document system (Drive, SharePoint, Confluence) can't tell the service that a file changed, and nothing tells other systems that an answer was approved or went stale.
6. **No exports.** An auditor can't take the question log or the evidence behind an answer away as CSV.
7. **Lists aren't paginated or filterable.** `/api/answers` and `/api/audit` return everything, with no status, user or text filter.
8. **Migrations are a single schema list.** `schema_version` is written once and never advanced, so a new table can't be added safely to an existing database.
9. **Settings accept any value.** There are no ranges or types, so `check_hour_utc: 99` is saved.
10. **The demo shows the same top-nav shell as other projects.** Citations aren't readable in context: there is no view of the cited provision with the clauses around it, there is no first-run path, and the narrow layout only stacks the panels.

## Plan for tonight

1. Migrations v2 to v4, API keys with hashed storage and revocation, a rate limit per key, settings with ranges, paginated and filtered lists, and CSV exports.
2. Workspace collections: a structure-aware chunker for policies and contracts (headings and numbered clauses), synthetic company documents, and team access enforced in retrieval and in the API.
3. A signed inbound webhook from document sources (HMAC, timestamp window, each event handled once) that re-ingests a document as a job, plus signed outbound webhooks behind an adapter.
4. Smart feature: an **obligation map**. Code-defined obligations are matched to the company's own clauses. Code extracts the deadlines and compares them with the law, and each row is marked met, conflict or missing.
5. Smart feature: **change impact**. When a provision changes, every company clause that cites it is flagged for its owner and the obligation map runs again.
6. Smart feature: **asked before**. A new question is matched against approved answers, so people see the reviewed answer before they ask again.
7. A new UI built around reading: a question thread next to a document reader that opens the cited clause in context, a persona switcher that shows team access, the obligation map, and a guided first run.
