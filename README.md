# Clause: GDPR and EU AI Act compliance assistant (RAG with verified citations)

A retrieval-augmented question-answering service for small businesses. It ingests the official
EUR-Lex texts of the GDPR and the EU AI Act, splits them along their legal structure, and
answers plain-language questions through `POST /ask`. Each answer cites the regulation, the
article (with paragraph and point) and the exact supporting text. Code checks every quote
against the official text before the answer is shown. If the two regulations don't cover a
question, the answer says so plainly, and every answer carries a short "general information,
not legal advice" note.

**Live demo: https://sibrahimpa1.github.io/eu-compliance-rag/**

Open-source MVP. Its only data is public EU legislation, and it contains no client code.

![Answer with citations](docs/screenshots/ask.png)

## The service

Around `/ask` is a small production-shaped service (`lexrag/service.py`, `lexrag/platform/`), shown on the demo's **Review** and **Admin** pages:

- **Questions as jobs.** Each question is a background job keyed by asker, question and day, so a double submit is answered once and a model outage retries with backoff. Every answer is audited with what it cited and any quote that failed the check.
- **A review queue decided by code.** An answer goes to the compliance lead when it isn't covered, when a citation failed the quote check, or when it cites a high-stakes provision (AI Act Article 5, Article 6 or Annex III; GDPR Article 9 or 22). Nobody approves the answer to their own question.
- **An answer library.** An approved answer is reused for the same question without a model call, and every quote in it is checked again against the current text first.
- **A watch on the official texts.** A nightly job compares EUR-Lex with the index provision by provision. A changed provision is re-indexed on its own job, and every reviewed answer citing it is marked stale and goes back for review, with its quotes checked against the new wording. The demo replays a corrigendum to AI Act Articles 4 and 26(2).
- **Roles and a hash-chained audit log.** Each entry carries the hash of the one before, so an edited or deleted entry breaks the chain.
- **Adapters with mocks** for EUR-Lex, Claude, Qdrant and Slack, **structured JSON logs**, and SQLite for the service's own state (`LEXRAG_DB`).

![Review: the queue, decisions and the corrigendum](docs/screenshots/review.png)

| Role | Can |
|---|---|
| Employee | Ask |
| Compliance lead | Ask, approve or reject answers (not their own), run the text check |
| Admin | Run the text check, manage the error queue and settings |
| Auditor | Read everything, including the audit log |

| Endpoint | What it does |
|---|---|
| `POST /ask` | One grounded answer, statelessly |
| `POST /api/questions` | Answer through the service: library, review rules, audit (`X-User` stands in for SSO) |
| `GET /api/answers`, `/api/review`, `/api/library` | The question log, the review queue, approved answers |
| `POST /api/review/{key}/approve\|reject` | Compliance lead only |
| `POST /api/texts/check` | Compare EUR-Lex with the index; changed provisions re-index |
| `GET /api/jobs`, `/api/errors`, `/api/audit`, `/api/logs`, `/health` | Admin |
| `POST /api/errors/{job}/retry\|drop`, `PUT /api/settings/{key}`, `POST /api/worker/run` | Admin |

## Run it

```bash
cp .env.example .env          # optional: add ANTHROPIC_API_KEY or OPENAI_API_KEY
docker compose up --build     # Qdrant + the API on http://localhost:8000 (docs at /docs)
```

```bash
curl -s localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question": "Do we need to appoint a data protection officer?"}'
```

On first start the API embeds the corpus into Qdrant, which takes a few minutes on a laptop
CPU. Later starts reuse the stored vectors. With no API key the service still runs: it answers
in extractive mode, quoting the top provisions instead of writing prose.

Without Docker:

```bash
pip install -r requirements.txt
uvicorn lexrag.api:app                     # in-memory vectors instead of Qdrant
python -m lexrag.evaluate --compare        # retrieval accuracy, all three modes
python -m pytest -q                        # tests; no model download, no API key
```

## Switching LLM providers

Two environment variables choose the model:

| `LLM_PROVIDER` | needs | default `LLM_MODEL` |
|---|---|---|
| `anthropic` | `ANTHROPIC_API_KEY` | `claude-opus-5-5` (server-side refusal fallback on) |
| `openai` | `OPENAI_API_KEY` | `gpt-4o-mini` |
| `replay` | nothing | recorded answers for the demo questions |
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

The CI runs the unit tests, the eval (it fails below 90% hit@5 on the 20 questions), and a
`docker compose up` smoke test that posts a question and checks the citation.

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

## Limits

- The corpus is the Official Journal text of each regulation, not a consolidated version
  with corrigenda.
- Rules that sit in other law, such as the ePrivacy rules on marketing emails or national
  implementing law, are outside the corpus. The answers say so.
- The demo page shows recorded answers for the showcase questions, labelled as such.
  Retrieval, the citation check and the eval on that page are real runs.

## Layout

```
lexrag/ingest.py      EUR-Lex download and structure-aware chunking
lexrag/retrieval.py   BM25, dense search, router, fusion, reference following
lexrag/answer.py      prompt, JSON schema, citation verification, not-covered gate
lexrag/llm.py         Anthropic, OpenAI, replay and extractive providers
lexrag/api.py         FastAPI: POST /ask, GET /health, GET /sources
lexrag/evaluate.py    retrieval eval with tuning and held-out splits
lexrag/site.py        builds the static demo in site/
data/raw/             the EUR-Lex HTML as downloaded
data/corpus.json      the chunks
evals/questions.json  20 questions, 12 held-out, 4 out of scope
```

## License

Code: MIT, see [LICENSE](LICENSE). The regulation texts in `data/` are © European Union,
https://eur-lex.europa.eu, reused under the Commission's reuse policy (Decision 2011/833/EU).
