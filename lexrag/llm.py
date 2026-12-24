"""LLM providers, chosen with LLM_PROVIDER: anthropic | openai | replay | extractive.

- anthropic: Claude through the official SDK, JSON-schema structured output.
- openai: OpenAI through the official SDK, JSON-schema structured output.
- replay: sample answers in data/replay.json for the showcase questions (offline demo).
- extractive: no model at all; quotes the top provisions. The default when no key is set,
  so the API always runs.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPLAY = ROOT / "data" / "replay.json"


class LLM:
    name = "base"

    def answer(self, system: str, question: str, sources: str, schema: dict, mapping: dict) -> dict:
        raise NotImplementedError


def user_prompt(question: str, sources: str) -> str:
    return f"Sources:\n\n{sources}\n\nQuestion: {question}"


def _parsed(text: str) -> dict:
    try:
        out = json.loads(text)
    except ValueError:
        raise ConnectionError("the model returned an incomplete answer") from None   # retried like an outage
    if not isinstance(out, dict):
        raise ConnectionError("the model returned an unexpected answer")
    return out


class AnthropicLLM(LLM):
    def __init__(self, model: str | None = None):
        import anthropic

        self.client = anthropic.Anthropic(timeout=60.0, max_retries=2)
        self.model = model or os.environ.get("LLM_MODEL", "claude-opus-5-5")
        self.effort = os.environ.get("LLM_EFFORT", "medium")
        self.name = f"anthropic:{self.model}"

    def answer(self, system, question, sources, schema, mapping) -> dict:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=system,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": user_prompt(question, sources)}],
        )
        if response.stop_reason == "refusal":
            return {"covered": False, "answer": "The model declined to answer this question.", "citations": []}
        return _parsed("".join(b.text for b in response.content if b.type == "text"))


class OpenAILLM(LLM):
    def __init__(self, model: str | None = None):
        from openai import OpenAI

        self.client = OpenAI(timeout=60.0, max_retries=2)
        self.model = model or os.environ.get("LLM_MODEL", "gpt-4o-mini")
        self.name = f"openai:{self.model}"

    def answer(self, system, question, sources, schema, mapping) -> dict:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user_prompt(question, sources)}],
            response_format={"type": "json_schema", "json_schema": {"name": "grounded_answer", "schema": schema, "strict": True}},
        )
        return _parsed(response.choices[0].message.content or "")


class ReplayLLM(LLM):
    """Sample answers keyed by question. Citations name provisions by id, so they stay valid
    whatever order the sources come back in."""

    name = "replay"

    def __init__(self, path: Path = REPLAY, fallback: LLM | None = None):
        self.records = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.fallback = fallback or ExtractiveLLM()

    @staticmethod
    def key(question: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", question.lower()).strip()

    def answer(self, system, question, sources, schema, mapping) -> dict:
        rec = self.records.get(self.key(question))
        if rec is None:
            return self.fallback.answer(system, question, sources, schema, mapping)
        ids = {c.id: sid for sid, c in mapping.items()}
        if "variants" in rec:
            # one sample per scope: the first whose sources were all in front of the model
            rec = next((v for v in rec["variants"] if all(c["id"] in ids for c in v["citations"])), rec["variants"][-1])
        cites = [{"source": ids.get(c["id"], c["id"]), "quote": c["quote"]} for c in rec["citations"]]
        return {"covered": rec["covered"], "answer": rec["answer"], "citations": cites}


class ExtractiveLLM(LLM):
    """No model: answer with the opening of each top provision, one per regulation first."""

    name = "extractive"

    def answer(self, system, question, sources, schema, mapping) -> dict:
        picked, regs = [], set()
        for sid, c in mapping.items():
            if c.regulation not in regs or len(picked) < 3:
                if c.kind == "recital" and len(picked) >= 1:
                    continue
                picked.append((sid, c))
                regs.add(c.regulation)
            if len(picked) >= 3:
                break
        lines, cites = [], []
        for sid, c in picked:
            body = re.sub(r"^\(?\d+\)?\.?\s+", "", c.text)        # drop the paragraph number
            sentence = re.split(r"(?<=[.;:])\s", body, maxsplit=1)[0]
            words = sentence.split() if len(sentence.split()) >= 8 else body.split()
            quote = " ".join(words[:40])
            lines.append(f"{c.label}{' (' + c.title + ')' if c.title else ''}: “{quote}”")
            cites.append({"source": sid, "quote": quote})
        answer = ("Offline mode (no model): these are the provisions that most directly address the question.\n"
                  + "\n".join(f"- {line}" for line in lines))
        return {"covered": True, "answer": answer, "citations": cites}


def get_llm(kind: str | None = None) -> LLM:
    kind = (kind or os.environ.get("LLM_PROVIDER", "")).lower()
    if not kind:
        kind = "anthropic" if os.environ.get("ANTHROPIC_API_KEY") else "openai" if os.environ.get("OPENAI_API_KEY") else "extractive"
    if kind == "anthropic":
        return AnthropicLLM()
    if kind == "openai":
        return OpenAILLM()
    if kind == "replay":
        return ReplayLLM()
    return ExtractiveLLM()
