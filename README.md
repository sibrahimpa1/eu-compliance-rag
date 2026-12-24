# Clause

Compliance answers from the GDPR, the EU AI Act and a company's own documents, and the work that follows
from them: fixing the clause that breaks a rule, classifying an AI system, handling a data breach in time.

**Live demo: https://sibrahimpa1.github.io/eu-compliance-rag/**

![Overview: what is met, the running breach clock and what needs you](docs/screenshots/overview.png)

Open-source MVP. The law texts are public EU legislation. The company, its people and its documents are
fictional. Not legal advice.

## What it does

**Answers with checked quotes.** Each answer cites the article or clause it rests on with the exact words. Code
compares every quote with the source and drops the ones that don't match; without a quote left there is no
answer. A team only searches the collections it may read, so an answer can't quote a contract to someone who
can't open it. High-stakes, uncovered or partly unproven answers go to a reviewer, never the person who asked.

**An obligation map with redlines.** Each obligation is written in code: the provision, the words a clause must
contain and any time limit. The map reads the periods your clauses state and compares them, so "5 working days"
against "72 hours" is a conflict. Every open row gets a proposed change: the legal period, the words a correction
of the law brought in, or a new clause where it belongs. The change is tried on a copy and the whole map runs
again before anyone accepts it. The document's owner decides, can undo, or downloads it for Word with tracked changes.

**A contract check that hands back the Word file.** Drop in a supplier's data processing agreement. It is read against
what GDPR Articles 28(3) and 33(2) ask for: each point is covered, incomplete, missing or contradicted, with the clause
that decides it. Tick the changes you want and download the same document with tracked changes, everything else in the
file untouched. In the demo the file never leaves the browser.

**AI system assessments.** Questions in the order of the AI Act lead to a class, the duties that follow and the
answers it rests on, each with what a different answer would change. "Not sure" is an answer: the result is then the
classes still possible. A second person signs, with evidence on every deciding answer.

**A breach clock.** 72 hours from the moment you became aware, however late it is recorded. It reads the
processor's deadline from its contract, shows when your own policy is later than the law, says who must be told at
which risk, and assembles the notification from the recorded facts. A case can't close with a step or a gap open.

**Changes reopen what rested on them.** When a provision or a clause changes, the approved answers that quote it,
the signed assessments that rely on it and the clauses that refer to it go back to a person.

![A supplier's contract with the proposed changes in place, next to what it must contain](docs/screenshots/contract.png)
![Obligations: a clause that breaks a deadline and the change that fixes it](docs/screenshots/map.png)
![An AI system: questions with evidence, and what the answers lead to](docs/screenshots/systems.png)
![A breach: facts, the 72-hour clock and the notification](docs/screenshots/breach.png)
![A question: the answer with its source cards, and the quote marked in the text](docs/screenshots/ask.png)

No model decides any of this. A model only drafts the wording of an answer; periods, classes, deadlines, access and
redlines are code. The browser demo runs a JavaScript copy of the same rules, and a test runs both on generated
cases and compares the results.

## Run it

```bash
cp .env.example .env          # optional: a model key; set LEXRAG_BOOTSTRAP_ADMIN_KEY for the /api routes
docker compose up --build     # Qdrant and the API on http://localhost:8000, docs at /docs
```

```bash
curl -s localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question": "Do we need to appoint a data protection officer?"}'
curl -s localhost:8000/api/redlines -H "Authorization: Bearer $LEXRAG_BOOTSTRAP_ADMIN_KEY"
curl -s localhost:8000/api/contracts/redline -H "Authorization: Bearer $LEXRAG_BOOTSTRAP_ADMIN_KEY" \
  --data-binary @data/samples/supplier-draft.md -o redline.docx     # or your own .docx
```

The first start embeds the law texts, which takes a few minutes on a laptop. Without a model key the API quotes the
closest provisions instead of writing prose.

```bash
pip install -r requirements.txt
uvicorn lexrag.api:app                     # without Docker, vectors in memory
python -m pytest -q                        # no model download, no key; the browser checks need Node
python -m lexrag.evaluate --compare        # retrieval accuracy
python -m lexrag.evaluate_workspace        # team access and obligation statuses
python -m lexrag.site --mode bm25          # the demo page, in site/index.html
```

| `LLM_PROVIDER` | Needs | Default `LLM_MODEL` |
|---|---|---|
| `anthropic` | `ANTHROPIC_API_KEY` | `claude-opus-5-5` |
| `openai` | `OPENAI_API_KEY` | `gpt-4o-mini` |
| `replay` | nothing | sample answers for the demo questions |
| `extractive` | nothing | no model, quotes the closest provisions |

Empty means: whichever key is set. The other settings are in [.env.example](.env.example).

## How it works

```
EUR-Lex HTML, company Markdown -> one chunk per paragraph, point, definition or numbered clause
  -> keyword and vector search per regulation, inside the collections the team may read
  -> the model answers from numbered sources as JSON -> code checks every quote
```

- **Chunks follow the legal structure**, so a hit is always citable as "Article 6(1)" or "Data Retention Policy 3.1".
  CI rebuilds the corpus from the committed EUR-Lex HTML and compares it.
- **Jobs** carry an idempotency key and a lease. If a worker dies the job is taken again, and the old worker can't
  overwrite the new result. A change to the law or a document commits as one or not at all.
- **Roles** say what a person may do, **teams** what they may read. Clause text is withheld from anyone who can't open
  its collection in answers, exports, flags, redlines and the map as well as in search.
- **The audit log** is hash-chained, so an edited, deleted or cut-off entry shows. The hashes aren't keyed: keep a copy
  of the newest one elsewhere if you need proof against someone who can write to the database.
- **Webhooks** are signed both ways. Outbound posts go only to public https addresses, checked after DNS resolves,
  and don't follow redirects.
- **The demo page** is one file. Its content policy allows only its own script, style and font, and no network calls.

`lexrag/obligations.py`, `redline.py`, `contract.py`, `assess.py` and `breach.py` hold the rules, `casework.py` and `service.py`
who may do what, `platform/` the store, jobs, audit, keys and webhooks, `web/` the demo.

| Endpoint | |
|---|---|
| `POST /ask` | One answer from the law, open only while no paid model is configured |
| `POST /api/questions`, `GET /api/answers`, `/api/answers/{key}/evidence`, `/api/export/answers.csv` | Ask as a team member; the log, evidence and export |
| `GET /api/review`, `POST /api/review/{key}/approve\|reject` | The review queue |
| `GET /api/obligations`, `/api/redlines`, `PUT /api/redlines/{obligation}`, `POST /api/redlines/{id}/accept\|reject\|undo`, `GET /api/redlines/{id}/docx` | The map and the changes that close its rows |
| `POST /api/contracts/check`, `/api/contracts/redline` | Check a processor's contract; the Word file with tracked changes. Takes a .docx or text, `?only=` picks the changes. The contract isn't stored |
| `GET\|POST /api/assessments`, `PATCH /api/assessments/{id}`, `POST /api/assessments/{id}/sign` | AI systems |
| `GET\|POST /api/breaches`, `PATCH /api/breaches/{id}`, `POST /api/breaches/{id}/notify\|complete\|people\|close` | Breach cases |
| `POST /api/documents`, `/api/webhooks/documents`, `/api/texts/check` | Bring in a document; compare EUR-Lex with the index |
| `GET /api/jobs`, `/api/errors`, `/api/audit`, `/api/settings`, `/api/keys` | Operations |
| `GET /health`, `/ready` | Liveness and readiness, no details |

## Accuracy

Retrieval at article level, from `python -m lexrag.evaluate --compare`. The tuning set shaped the glossary and the
weights, so the held-out set is the number to trust.

| Search | Tuning set: first / top five | Held-out set: first / top five |
|---|---|---|
| Keywords | 90% / 100% | 50% / 75% |
| Vectors (bge-small) | 90% / 100% | 58% / 92% |
| Both, in use | 100% / 100% | 67% / 83% |

On the held-out set vectors alone find more of the expected articles in the top five; both together rank the right one
first more often. Both sets are small (20 and 12 questions). The workspace eval fails the build if a team is ever shown
a clause it can't read.

## Limits

- It sorts facts and computes deadlines. It doesn't track from which date an AI Act duty applies, and it doesn't cover
  national law or the ePrivacy rules.
- The law is the Official Journal text, not a consolidated version. The corrections in the demo are samples.
- The obligation list is a starting set, and clauses are matched by words: a clause that says the same thing in
  unusual words shows as missing.
- The contract check looks for words too, in English, in the body text of a .docx: not in headers, footnotes or PDFs. "Covered"
  means the words are there, not that the clause is good. Have a lawyer read the changes before they go out.
- Recording a notification keeps what was sent and when. It doesn't send anything to an authority.
- In the demo, answers to the listed questions are samples written for it, other questions return the closest
  passages, and your changes stay in your browser.

## License

Code: MIT, see [LICENSE](LICENSE). The regulation texts in `data/` are © European Union,
https://eur-lex.europa.eu, reused under the Commission's reuse policy (Decision 2011/833/EU).
The demo page embeds the Figtree font (OFL) and Lucide icons (ISC), with their licences in `lexrag/web/fonts/`.
