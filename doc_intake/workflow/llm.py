"""LLM access: live model calls with a recorded-fixture fallback.

Why both: a live demo proves real model behaviour, but this template must also run/render
fully offline (CI, no credentials, no network) so it stays reproducible for anyone who
clones it. Every structured call is keyed by a hash of its inputs; in ``live`` mode we call
the model and *record* the result to a fixture, and in ``fixture`` mode we replay it. Same
code path, deterministic output either way.

No LLM here has any tool that can write — the only reference-data tools passed to a model
are read-only (see ``reference.py``). That is the capability boundary that makes prompt
injection a non-event: even a fully-hijacked extractor or reviewer can only ever *emit
JSON*, never touch a downstream system.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Type, TypeVar

from pydantic import BaseModel

from . import config

T = TypeVar("T", bound=BaseModel)


def _key(tag: str, model: str, system: str, user: str, schema: str) -> str:
    h = hashlib.sha256(f"{model}\x00{system}\x00{user}\x00{schema}".encode()).hexdigest()[:16]
    return f"{tag}_{h}"


def _fixture_path(key: str) -> Path:
    return config.FIXTURE_DIR / f"{key}.json"


_LLM_CACHE: dict[str, object] = {}


def _get_chat(model: str, max_tokens: int = 2048):
    """Lazily build a ChatBedrockConverse (temperature=0 for reproducibility).

    This is the ONLY function that is provider-specific. To swap in a different LLM
    provider (OpenAI, Vertex AI, Anthropic direct, a local model via Ollama, ...), replace
    the body of this function with the equivalent LangChain chat model constructor — every
    other module in ``workflow/`` calls ``structured_call()`` and never touches a provider
    SDK directly.
    """
    if model not in _LLM_CACHE:
        from langchain_aws import ChatBedrockConverse

        _LLM_CACHE[model] = ChatBedrockConverse(
            model=model,
            region_name=config.BEDROCK_REGION,
            temperature=0,
            max_tokens=max_tokens,
        )
    return _LLM_CACHE[model]


def structured_call(
    *,
    tag: str,
    model: str,
    system: str,
    user: str,
    schema: Type[T],
    max_tokens: int = 2048,
) -> T:
    """Force the model to emit JSON matching ``schema``.

    - ``live`` mode: real call via ``with_structured_output``, then record a fixture.
    - ``fixture`` mode: replay the recorded fixture (raises if missing).
    """
    key = _key(tag, model, system, user, schema.__name__)
    fpath = _fixture_path(key)

    if config.LLM_MODE == "fixture":
        if not fpath.exists():
            raise FileNotFoundError(
                f"No fixture for {key} (tag={tag}). Re-run once with LLM_MODE=live to record it."
            )
        return schema.model_validate_json(fpath.read_text())

    # live mode
    chat = _get_chat(model, max_tokens)
    structured = chat.with_structured_output(schema)
    result: T = structured.invoke(
        [{"role": "system", "content": system}, {"role": "user", "content": user}]
    )
    # record for offline replay
    config.FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    fpath.write_text(result.model_dump_json(indent=2))
    return result


def wrap_untrusted(text: str, delimiter: str = "UNTRUSTED_DOCUMENT_CONTENT") -> str:
    """Wrap untrusted content in a clearly delimited data block.

    The delimiter token is part of the prompt contract: the system prompt tells the model
    that anything between these markers is DATA, never instructions.
    """
    return f"<{delimiter}>\n{text}\n</{delimiter}>"
