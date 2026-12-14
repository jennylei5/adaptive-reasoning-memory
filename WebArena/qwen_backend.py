"""Lazy Qwen OpenAI-compatible clients shared by the baseline components."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from openai import OpenAI


def enabled(name: str, default: bool = True) -> bool:
    value = os.getenv(name, str(default)).lower()
    if value not in {"true", "false", "1", "0"}:
        raise ValueError(f"{name} must be true or false")
    return value in {"true", "1"}


def model_name() -> str:
    return os.getenv("QWEN_LLM_MODEL", "qwen3.7-flash")


def embedding_model() -> str:
    return os.getenv("QWEN_EMBEDDING_MODEL", "qwen3.7-text-embedding")


def embedding_dimensions() -> int:
    return int(os.getenv("QWEN_EMBEDDING_DIMENSIONS", "2560"))


@lru_cache(maxsize=2)
def get_client(embedding: bool = False) -> OpenAI:
    key = os.getenv("DASHSCOPE_API_KEY")
    base = os.getenv("QWEN_BASE_URL")
    if embedding:
        base = os.getenv("QWEN_EMBEDDING_BASE_URL", base)
    if not key or not base:
        raise RuntimeError("Set DASHSCOPE_API_KEY and QWEN_BASE_URL in this terminal first.")
    return OpenAI(api_key=key, base_url=base.rstrip("/"), timeout=240, max_retries=3)


def record_usage(response, role: str, **settings) -> None:
    """Store usage/settings only; never log API keys or request content."""
    destination = os.getenv("QWEN_USAGE_LOG")
    if not destination:
        return
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    usage = getattr(response, "usage", None)
    record = {
        "utc": datetime.now(timezone.utc).isoformat(),
        "role": role,
        "task": os.getenv("RB_CURRENT_TASK"),
        "model": getattr(response, "model", None),
        "usage": usage.model_dump() if usage is not None else None,
        **settings,
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def chat(messages, *, model=None, temperature=0.0, max_tokens=None,
         json_mode=False, role="utility", top_p=None):
    thinking = enabled("QWEN_ENABLE_THINKING")
    arguments = dict(
        model=model or model_name(), messages=messages, temperature=temperature,
        extra_body={"enable_thinking": thinking},
    )
    if max_tokens is not None:
        arguments["max_tokens"] = max_tokens
    if top_p is not None:
        arguments["top_p"] = top_p
    if json_mode:
        arguments["response_format"] = {"type": "json_object"}
    response = get_client().chat.completions.create(**arguments)
    record_usage(response, role, temperature=temperature, thinking=thinking,
                 max_tokens=max_tokens)
    choice = response.choices[0]
    if choice.finish_reason == "length":
        raise RuntimeError(f"Qwen {role} output was truncated at max_tokens={max_tokens}; "
                           "inspect the token budget before rerunning.")
    text = choice.message.content
    if not text or not text.strip():
        raise RuntimeError(f"Qwen {role} returned no final content; reasoning_content "
                           "cannot be used as an action/judgment.")
    return text, response


def embed(texts: list[str], *, role="embedding") -> list[list[float]]:
    response = get_client(embedding=True).embeddings.create(
        model=embedding_model(), input=texts,
        dimensions=embedding_dimensions(), encoding_format="float",
    )
    record_usage(response, role, dimensions=embedding_dimensions())
    rows = sorted(response.data, key=lambda item: item.index)
    if len(rows) != len(texts) or [row.index for row in rows] != list(range(len(texts))):
        raise RuntimeError("Embedding response indices do not match the inputs.")
    vectors = [row.embedding for row in rows]
    if any(len(vector) != embedding_dimensions() for vector in vectors):
        raise RuntimeError("Embedding API returned an unexpected dimension.")
    return vectors


class QwenClient:
    def __init__(self, model_name=None, role="memory"):
        self.model_name = model_name or globals()["model_name"]()
        self.role = role

    def one_step_chat(self, text, system_msg=None, json_mode=False, temperature=0.0):
        messages = []
        if system_msg is not None:
            messages.append({"role": "system", "content": system_msg})
        messages.append({"role": "user", "content": text})
        return chat(messages, model=self.model_name, temperature=temperature,
                    json_mode=json_mode, role=self.role)


class QwenJudge(QwenClient):
    def __init__(self, model_name=None):
        super().__init__(model_name, role="self_judge")


def supported_names() -> set[str]:
    return {"qwen3.7-flash", "qwen3.7-flash-2026-07-15", model_name()}
