# Clause: compliance answers from the law and your own documents (RAG with verified citations)

A retrieval-augmented question-answering platform for compliance questions. It answers from two
kinds of source side by side: the official EUR-Lex texts of the GDPR and the EU AI Act, split along
their legal structure, and the company's own policies, contracts and procedures, split by section
and numbered clause. Each answer cites the article or clause it rests on with the exact supporting
text, and code checks every quote against the source before the answer is shown. Each team only
searches the collections it may read. An obligation map checks in code whether the company's own
clauses meet what the law requires, for example a breach-notification deadline longer than the
GDPR allows. When the law or a document changes, everything that relied on the old wording goes
back to a person.

**Live demo: https://sibrahimpa1.github.io/eu-compliance-rag/**

Open-source MVP. The law texts are public EU legislation; the company documents are synthetic
(a fictional logistics company), and there is no client code or data.

![Ask: the answer, its sources and the reader](docs/screenshots/ask.png)

## Your own documents, per team

- **Collections.** The law is one collection; company policies, vendor contracts and HR procedures
  are others (`lexrag/workspace.py`). Documents arrive as Markdown with front matter (collection,
  owner, version) through an upload endpoint or a signed webhook from SharePoint, Google Drive or
  Confluence, and are re-ingested as a job.
- **Chunking by structure.** One chunk per numbered clause ("3.1") with its section heading, so a
  hit is citable as "Data Retention Policy §3.1". A malformed document (no front matter, an unknown
  collection, a clause number used twice) is refused before it reaches the index.
- **References resolved.** "Article 26(2) of the AI Act" inside a policy is resolved to that
  provision in the index. That link is what change impact runs on.
- **Team access in retrieval.** Each collection lists the teams that may read it. Retrieval only
  searches the collections of the asking user's team, so a contract clause can't reach Sales
  whatever the question. `GET /api/clauses/{id}` answers 403 and the refusal is audited. The
  workspace eval fails the build on a single leaked clause.

## The obligation map

`lexrag/obligations.py` writes each obligation down in code: the provision it comes from, the words a
clause meeting it must contain and, where the law sets one, the longest period allowed. Code finds
the matching clauses, reads the periods they state ("5 working days", "48 hours", "one month") and
compares them with the law. Working days count as calendar time stretched over weekends. Each row is
**met**, **conflict**, **missing**, or **recheck** when its provision changed on EUR-Lex after the clause
was written. No model decides a row. In the demo the retention policy gives the Data Protection
Officer 5 working days to notify a breach where the GDPR allows 72 hours, so that row is a conflict.

![The obligation map](docs/screenshots/map.png)

## From the map to the fix

- **Redlines** (`lexrag/redline.py`). Each open row gets a proposed clause change, written by code: the legal
  period instead of the one that breaks it, the words a corrigendum changed carried over, or a new clause in
  the document it belongs to. The change is tried on a copy first and the whole map runs again, so you see
  what it closes and what it would break. The document's owner accepts it, can undo it, or exports it to Word
  with tracked changes.
- **AI system assessments** (`lexrag/assess.py`). Questions in the order of the AI Act (Article 3, 5, 6, Annex III)
  lead to a class, the duties that follow and the answers it rests on. "Unsure" is an answer: the result is then
  the set of classes still possible. A second person signs, with evidence on every deciding answer, and the
  assessment reopens when a provision or clause it rests on changes.
- **Breach clock** (`lexrag/breach.py`). 72 elapsed hours from awareness, the processor's deadline from its
  contract, who has to be told at which risk, the Article 33(3) items still missing, and a notification
  assembled from the recorded facts. A case can't close with a step or a gap open.

These sort facts and compute deadlines. They are not legal advice, and they don't track from which date each
AI Act duty applies.

## Change impact

- **The law changes.** When the nightly check finds a corrected provision, reviewed answers citing
  it go back for review, and every company clause relying on it is flagged for its document's
  owner. The obligation built on it shows "recheck" until the owner resolves the flag.
- **A document changes.** The signed document webhook (HMAC-SHA256 over timestamp and body, a
  five-minute window, each event id once) queues a re-ingest. Code compares the clauses (added,
  changed, removed) and runs the obligation map again; every status change is recorded and sent
  out. In the demo the AI Use Policy gains a training section and AI literacy moves from missing to met.
- **Asked before.** A new question is matched against approved answers, so people see the
  reviewed answer before asking again. The match threshold is a setting.

![Changes: flagged clauses, the webhook and the corrigendum](docs/screenshots/changes.png)

## The service

Around `/ask` is a small production-shaped service (`lexrag/service.py`, `lexrag/platform/`), shown on the demo's **Review** and **Admin** pages:

- **Questions as jobs.** Each question is a background job keyed by asker, question and day, so a double submit is answered once and a model outage retries with backoff. Every answer is audited with what it cited and any quote that failed the check.
- **A review queue decided by code.** An answer goes to the compliance lead when it isn't covered, when a citation failed the quote check, or when it cites a high-stakes provision (AI Act Article 5, Article 6 or Annex III; GDPR Article 9 or 22). Nobody approves the answer to their own question.
- **An answer library.** An approved answer is reused for the same question without a model call, and every quote in it is checked again against the current text first.
- **A watch on the official texts.** With `LEXRAG_EURLEX=live` a nightly job compares EUR-Lex with the index provision by provision; without it the check replays a sample corrigendum. If more than a few dozen provisions differ, the page itself changed and nothing is applied. A changed provision is re-indexed on its own job, and every reviewed answer citing it is marked stale and goes back for review, with its quotes checked against the new wording. The demo replays a corrigendum to AI Act Articles 4 and 26(2).
- **Roles and a hash-chained audit log.** Each entry carries the hash of the one before and the newest hash is kept apart, so an edited, deleted or cut-off entry shows. The hashes aren't keyed: copy the head elsewhere if you need proof against someone who can write to the database.
- **Access follows the text.** An approved answer, a flag, an evidence pack or an obligation row that rests on a collection a team can't read is withheld or stripped of that text, not only the search results.
- **Work survives a crash.** A background worker leases each job; if it dies, the job is taken again. Changes to a document or a provision commit as one.
- **API keys and rate limits.** Every `/api` route takes `Authorization: Bearer clk_...`. Keys are issued by an admin, stored only as a SHA-256, revocable, and limited per key (a token bucket; a refused request gets `429` with `Retry-After`). Behind an SSO proxy, `LEXRAG_TRUST_X_USER=1` accepts the proxy's `X-User` header instead.
- **Outbound webhooks.** Set `CLAUSE_WEBHOOK_SECRET` and approved and stale answers, flagged clauses, obligation changes and document updates are posted to your endpoint with an `X-Clause-Signature` header, as retried jobs. Targets must be public https addresses: private ranges are refused after DNS resolves, and redirects aren't followed.
- **Exports.** The question log as CSV, and an evidence pack per answer: its quotes, the hash of each cited text, whether each quote is still in today's text, and its audit trail.
- **Settings with types and ranges**, paged and filtered lists, and **numbered migrations** recorded in `schema_migrations`.
- **Adapters with mocks** for every integration (EUR-Lex, Slack and the outbound webhooks also have live clients), **structured JSON logs**, and SQLite for the service's own state (`LEXRAG_DB`).

![Review: the queue, decisions and asked before](docs/screenshots/review.png)

| Role | Can |
|---|---|
| Employee | Ask, and see their own questions |
| Compliance lead | Ask, approve or reject answers (not their own), run the text check, ingest documents, read the obligation map, export |
| Admin | Run the text check, ingest documents, manage the error queue, settings and API keys |
| Auditor | Read everything, including the audit log and the obligation map; export |

Roles say what a person may do; teams say what they may read. In the demo Mira (Legal) reads every
collection, Jonas (HR) reads policies and HR procedures, and Ana (Sales) reads the law and the policies.

| Endpoint | What it does |
|---|---|
| `POST /ask` | One grounded answer, statelessly |
| `POST /api/questions` | Answer through the service, from the collections the key's team may read: library, review rules, audit, and approved answers to similar questions |
| `GET /api/answers?status=&asker=&q=&offset=&limit=` | The question log, paged and filtered; employees see their own |
| `GET /api/answers/{key}/evidence`, `GET /api/export/answers.csv` | Evidence pack for one answer; the question log as CSV |
| `GET /api/review`, `/api/library`, `/api/library/similar?q=` | The review queue, approved answers, "asked before" |
| `GET /api/collections`, `/api/clauses/{id}` | What your team can read; one clause or provision in context (403 otherwise) |
| `POST /api/documents`, `POST /api/webhooks/documents` | Ingest a document as a job; the signed change notice from a document source |
| `GET /api/obligations`, `/api/flags`, `POST /api/flags/{id}/resolve` | The obligation map with its history; clauses flagged by a change in the law |
| `GET /api/redlines`, `PUT /api/redlines/{obligation}`, `POST /api/redlines/{id}/accept\|reject\|undo`, `GET /api/redlines/{id}/docx` | The change that closes each open row, with its effect; only the document's owner decides |
| `GET\|POST /api/assessments`, `PATCH /api/assessments/{id}`, `POST /api/assessments/{id}/sign` | AI system assessments; signed by compliance, never by the last editor |
| `GET\|POST /api/breaches`, `PATCH /api/breaches/{id}`, `POST /api/breaches/{id}/notify\|complete\|people\|close` | Breach cases; a step that isn't possible yet says what it needs |
| `GET\|POST /api/keys`, `DELETE /api/keys/{id}`, `GET /api/settings` | API keys (admin); settings with their types and ranges |
| `POST /api/review/{key}/approve\|reject` | Compliance lead only |
| `POST /api/texts/check` | Compare EUR-Lex with the index; changed provisions re-index |
| `GET /api/status`, `/api/jobs`, `/api/errors`, `/api/audit`, `/api/logs` | Compliance lead, admin, auditor |
| `GET /health`, `/ready` | The process is up; the database, index and worker are ready. No key, no details |
| `POST /api/errors/{job}/retry\|drop`, `PUT /api/settings/{key}`, `POST /api/worker/run` | Admin |

## Run it

```bash
cp .env.example .env          # optional: add ANTHROPIC_API_KEY or OPENAI_API_KEY; set LEXRAG_BOOTSTRAP_ADMIN_KEY
docker compose up --build     # Qdrant + the API on http://localhost:8000 (docs at /docs)
```

```bash
# /ask is open while no paid model is configured; with an API key for one it needs a Clause key too
curl -s localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question": "Do we need to appoint a data protection officer?"}'
curl -s localhost:8000/api/obligations -H "Authorization: Bearer $LEXRAG_BOOTSTRAP_ADMIN_KEY"
```

The offline service demo (the whole week in the live demo: questions, reviews, the corrigendum,
keys, the document webhook and the obligation map) runs with no key and no model:

```bash
python -c "from lexrag.retrieval import Retriever; from lexrag.service import demo_run; demo_run(retriever=Retriever(mode='bm25'))"
```

On first start the API embeds the corpus into Qdrant, which takes a few minutes on a laptop
CPU. Later starts reuse the stored vectors. With no API key the service still runs: it answers
in extractive mode, quoting the top provisions instead of writing prose.

Without Docker:

```bash
pip install -r requirements.txt
uvicorn lexrag.api:app                     # in-memory vectors instead of Qdrant
python -m lexrag.evaluate --compare        # retrieval accuracy, all three modes
python -m lexrag.evaluate_workspace        # team access, company clauses, obligation statuses
python -m pytest -q                        # tests; no model download, no API key
```

## Switching LLM providers

Two environment variables choose the model:

| `LLM_PROVIDER` | needs | default `LLM_MODEL` |
|---|---|---|
| `anthropic` | `ANTHROPIC_API_KEY` | `claude-opus-5-5` (server-side refusal fallback on) |
| `openai` | `OPENAI_API_KEY` | `gpt-4o-mini` |
| `replay` | nothing | sample answers for the demo questions |
| `extractive` | nothing | no model; quotes the top provisions |

If `LLM_PROVIDER` is left empty, the service picks whichever key is present. Both providers use
JSON-schema structured output, and both go through the same citation check.

## Re-ingesting updated texts

```bash
python -m lexrag.ingest              # downloads both texts from EUR-Lex again, rebuilds data/corpus.json
python -m lexrag.ingest --offline    # rebuilds from data/raw/*.html already in the repo
docker compose down -v && docker compose up --build   # re-index Qdrant from the new corpus
```

The download is validated before anything is overwritten: if EUR-Lex returns a page without
the expected structure, the old copy is kept. To follow a consolidated version or add another
act, add its CELEX number to `SOURCES` in `lexrag/ingest.py`. The CI checks that the committed
corpus rebuilds exactly from the committed HTML.

## How it works

```
EUR-Lex HTML → chunks by article / paragraph / point / recital / annex point
            → BM25 + dense vectors (bge-small, Qdrant) → regulation router
            → hybrid search per regulation, fused → follow references
            → model answers from numbered sources as JSON
            → code keeps only citations whose quote is in the cited provision → /ask
```

**Chunking by legal structure** (`lexrag/ingest.py`). The EUR-Lex HTML marks every article
(`art_6`), paragraph (`006.001`), recital and annex. Each numbered paragraph becomes one chunk,
so a hit is always citable as "Article 6(1)". Paragraphs longer than about 2,800 characters are
split at their own points (a), (b)… with the lead-in sentence kept on every piece, and a roman
"(i)" inside point (h) is never mistaken for point (i). The definitions articles are split per
term, so GDPR Article 4(11) is the definition of consent. Annexes split at their numbered
points; for Annex VIII, whose sections restart the numbering, the section is part of the
point (A.1). Every chunk keeps its regulation, article, paragraph, point, title, chapter,
EUR-Lex link and the references it makes to the other regulation.

![Chunking](docs/screenshots/chunking.png)

**Retrieval** (`lexrag/retrieval.py`):
- A router decides whether a question is about the GDPR, the AI Act or both.
- A small glossary appends legal terms to plain words. "Delete" adds "erasure", and "chatbot"
  adds "interact directly with natural persons". The original wording is always kept.
- BM25 and dense search run per regulation and are fused with weighted reciprocal rank.
  Recitals are weighted slightly below articles, because recitals explain and articles are
  what gets cited.
- Explicit references in the question ("Article 22", "Annex III") are looked up directly.

**Questions that span both regulations.** Each regulation is searched separately and the
results are interleaved, so the GDPR's larger body of text can't crowd out the AI Act. The
service then follows references:
- When an AI Act hit cites "Article 9(1) of Regulation (EU) 2016/679", that GDPR provision is
  pulled in.
- When the top hit says "referred to in Article 6(2)", that article is pulled in too.

The prompt asks the model to say what each regulation requires and how the two connect.

**Answers and citations** (`lexrag/answer.py`). The model returns JSON: whether the sources
cover the question, the answer, and a source number plus an exact quote for each citation.
Code then checks every citation:
- A citation is kept only if its quote appears in the provision it names. Quotes are compared
  after normalising whitespace and quote marks.
- If no citation survives, the answer is replaced with "could not back an answer". An
  unsupported answer is never shown.
- If the closest provision scores below a calibrated threshold, the question is answered
  "not covered" before any model call.

## Accuracy

`python -m lexrag.evaluate --compare` scores retrieval at article level against
`evals/questions.json`. Results from the last run:

| Retrieval | Tuning set (20): hit@1 / hit@5 / MRR | Held-out set (12): hit@1 / hit@5 / MRR |
|---|---|---|
| BM25 only | 90% / 100% / 0.94 | 50% / 75% / 0.59 |
| Dense only (bge-small) | 90% / 100% / 0.95 | 58% / 92% / 0.71 |
| **Hybrid (used)** | **100% / 100% / 1.00** | **67% / 83% / 0.74** |

The two sets are scored separately for a reason:
- The 20 questions in the brief were used to tune the glossary and the fusion weights, so 100%
  there is optimistic.
- The 12 held-out questions were written after tuning and never used for it. They are the
  honest number.
- On the held-out set, dense alone finds more of the expected articles in the top 5 than
  hybrid does. Hybrid ranks the right article first more often.
- The two held-out misses are an automated loan decision (GDPR Article 22 didn't reach the
  top 5) and "does the GDPR still apply alongside the AI Act" (AI Act Article 2(7)).
- The next step is a bigger held-out set before the fusion weights are trusted.

Out of scope: four questions on VAT, trademarks, minimum wage and holidays were all refused,
and none of the in-scope questions was wrongly refused. The threshold margin is small
(in-scope questions score from about 0.75 up, the off-topic ones up to 0.66), so it is
recalibrated whenever the corpus or the embedding model changes. The model's own
"not covered" judgement is the second line of defence.

**The workspace eval** (`evals/workspace.json`, `python -m lexrag.evaluate_workspace`) asks questions
as different teams. A team that may read the collection must get the expected clause in the top 3;
a team that may not must never see a clause from it, anywhere in what retrieval returns. The obligation
statuses must match a reviewer's reading of the documents. It runs on keyword retrieval, so it needs
no model, and a single leak fails CI.

The CI runs the unit tests, the workspace eval, the offline service demo, the law eval (it fails
below 90% hit@5 on the 20 questions), and a `docker compose up` smoke test that posts a question and
checks the citation.

![Accuracy](docs/screenshots/eval.png)

## Design choices

- **Structure over token windows.** A fixed-size window cuts "Article 6(1)(f)" in half and
  loses the citation. A legal paragraph is the unit people cite, so it is the unit retrieved.
- **The model drafts, code verifies.** A wrong article number in a compliance tool does more
  harm than no answer, so quotes are checked against the source and unsupported answers are
  dropped.
- **Per-regulation search for cross-cutting questions.** Two corpora of different size and
  vocabulary don't compete fairly in one ranked list.
- **Local embeddings.** Indexing needs no API key and no data leaves the machine; only the
  final answer call goes to the chosen LLM.
- **Honest numbers.** The eval keeps a held-out split and reports where hybrid loses.
- **Access is a retrieval rule, not a UI rule.** A team's collections decide what is searched, so a
  model can't quote what it was never given, and the eval proves it on every build.
- **Obligations in code, not in a prompt.** Deadlines are read from clauses and compared as numbers,
  so "5 working days" against "72 hours" is a conflict every time, with the reason written out.
- **A casebook, not a dashboard.** The demo reads like a document: a table of contents, a reader
  that opens every citation with the clauses around it, and a persona switch that shows team access.

## Limits

- The corpus is the Official Journal text of each regulation, not a consolidated version
  with corrigenda.
- Rules that sit in other law, such as the ePrivacy rules on marketing emails or national
  implementing law, are outside the corpus. The answers say so.
- The demo page shows sample answers for the showcase questions (`data/replay.json`), written for the demo
  rather than returned by a model call.
  Retrieval, the citation check, team access, the obligation map and the evals on that page are real runs.
- Company documents are matched with keyword search (BM25 with a small synonym list); the law also
  uses dense vectors. The obligation list covers nine obligations as a starting set, not a full
  compliance programme.

## Layout

```
lexrag/ingest.py      EUR-Lex download and structure-aware chunking
lexrag/retrieval.py   BM25, dense search, router, fusion, reference following
lexrag/answer.py      prompt, JSON schema, citation verification, not-covered gate
lexrag/llm.py         Anthropic, OpenAI, replay and extractive providers
lexrag/api.py         FastAPI: POST /ask, GET /health, GET /sources
lexrag/evaluate.py    retrieval eval with tuning and held-out splits
lexrag/workspace.py   company documents: clause chunking, collections, team access, scoped retrieval
lexrag/obligations.py the obligation map: obligations, periods read in code, statuses
lexrag/evaluate_workspace.py  team access and clause retrieval eval, obligation statuses
lexrag/service.py     jobs, review, library, the watch on EUR-Lex, change impact, webhooks, exports
lexrag/platform/      store and migrations, jobs, audit chain, roles, API keys, rate limits, webhook signing
lexrag/site.py        builds the static demo in site/ (lexrag/web/: style, app, ops)
data/workspace/       the synthetic company documents
data/raw/             the EUR-Lex HTML as downloaded
data/corpus.json      the chunks
evals/questions.json  20 questions, 12 held-out, 4 out of scope
evals/workspace.json  team access cases and obligation statuses
```

## License

Code: MIT, see [LICENSE](LICENSE). The regulation texts in `data/` are © European Union,
https://eur-lex.europa.eu, reused under the Commission's reuse policy (Decision 2011/833/EU).
