"""Local OpenAI + Claude + optional Gemini model gateway for NVIDIA Auto Ontology.

Provides:
- /v1/chat/completions:
  - OpenAI models -> forwarded to OpenAI /v1/chat/completions
  - Claude models -> translated to native Anthropic /v1/messages with
    output_config.effort (default "medium"), automatic ephemeral prompt caching
    (system, tools, and conversation prefix), tool_use/tool_result round-trip,
    and true incremental OpenAI SSE streaming.
  - Gemini models (optional) -> translated to native Google Gemini
    /v1beta/models/{model}:generateContent & :streamGenerateContent?alt=sse
    with systemInstruction, functionDeclarations/functionCall/functionResponse,
    thought filtering, and true incremental OpenAI SSE streaming.
- /v1/embeddings: injects OpenAI dimensions=2048 to match pgvector halfvec(2048)
  with an in-memory SHA-256 LRU embedding cache.
- /v1/rerank, /v1/reranking, /v1/ranking: cosine-similarity rerank shim over cached embeddings
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    openai_api_key: str = ""
    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_chat_base_url: str = ""
    openai_chat_api_key: str = ""
    openai_embed_base_url: str = ""
    openai_embed_api_key: str = ""
    allow_keyless_local_openai: bool = True
    anthropic_base_url: str = "https://api.anthropic.com/v1"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"
    openai_embed_model: str = "text-embedding-3-large"
    embed_dimensions: int = 2048
    anthropic_reasoning_effort: str = "medium"
    anthropic_version: str = "2023-06-01"
    anthropic_relax_tool_choice: bool = True
    anthropic_prompt_caching: bool = True
    embed_cache_maxsize: int = 4096
    embed_cache_path: str = ""
    gateway_fast_model: str = ""
    gateway_request_timeout_s: float = 180.0


_LOCAL_OPENAI_HOSTS = frozenset(
    {"localhost", "127.0.0.1", "::1", "host.docker.internal", "ollama", "vllm"}
)


_PLACEHOLDER_KEY_MARKERS = (
    "your-openai-key",
    "your-anthropic-key",
    "your-gemini-key",
    "your-api-key",
    "your-key-here",
    "placeholder",
    "change-me",
    "replace-me",
)


def _is_valid_api_key(raw: str) -> bool:
    key = (raw or "").strip()
    if not key:
        return False
    lower = key.lower()
    if lower.startswith(("sk-proj-your-", "sk-ant-your-")):
        return False
    return not any(marker in lower for marker in _PLACEHOLDER_KEY_MARKERS)


def _is_local_openai_url(base_url: str) -> bool:
    host = (urlparse((base_url or "").strip()).hostname or "").lower()
    return host in _LOCAL_OPENAI_HOSTS


def _resolve_chat_endpoint(cfg: Settings) -> tuple[str, str]:
    base_url = (
        (cfg.openai_chat_base_url or "").strip()
        or (cfg.openai_base_url or "").strip()
        or "https://api.openai.com/v1"
    )
    api_key = (cfg.openai_chat_api_key or "").strip() or (cfg.openai_api_key or "").strip()
    return base_url, api_key


def _resolve_embed_endpoint(cfg: Settings) -> tuple[str, str]:
    base_url = (
        (cfg.openai_embed_base_url or "").strip()
        or (cfg.openai_base_url or "").strip()
        or "https://api.openai.com/v1"
    )
    api_key = (cfg.openai_embed_api_key or "").strip() or (cfg.openai_api_key or "").strip()
    return base_url, api_key


def _is_openai_endpoint_configured(
    base_url: str,
    api_key: str,
    *,
    allow_keyless_local: bool,
) -> bool:
    if _is_valid_api_key(api_key):
        return True
    return allow_keyless_local and _is_local_openai_url(base_url)


def _build_openai_headers(api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if _is_valid_api_key(api_key):
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    return headers


class EmbeddingLRUCache:
    """Content-addressed LRU cache for embeddings with optional JSONL disk persistence."""

    def __init__(
        self,
        maxsize: int = 4096,
        cache_path: str | Path | None = None,
    ) -> None:
        self.maxsize = max(0, int(maxsize))
        self._store: OrderedDict[str, list[float]] = OrderedDict()
        self.hits = 0
        self.misses = 0
        self._lock = threading.Lock()
        raw_path = str(cache_path or "").strip()
        self._cache_path: Path | None = Path(raw_path) if raw_path else None
        if self._cache_path is not None and self.maxsize > 0:
            self._load_from_disk()

    def _load_from_disk(self) -> None:
        if self._cache_path is None or not self._cache_path.exists():
            return
        with self._cache_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    record = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not isinstance(record, dict):
                    continue
                key = record.get("key")
                vec = record.get("vector")
                if not isinstance(key, str) or not key or not isinstance(vec, list):
                    continue
                self._store[key] = [float(x) for x in vec]
                self._store.move_to_end(key)
                while len(self._store) > self.maxsize:
                    self._store.popitem(last=False)

    @staticmethod
    def _make_key(model: str, dimensions: int, text: str) -> str:
        raw = f"{model}\0{dimensions}\0{text}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def get(self, model: str, dimensions: int, text: str) -> list[float] | None:
        if self.maxsize <= 0:
            self.misses += 1
            return None
        key = self._make_key(model, dimensions, text)
        with self._lock:
            vec = self._store.get(key)
            if vec is None:
                self.misses += 1
                return None
            self._store.move_to_end(key)
            self.hits += 1
            return vec

    def put(self, model: str, dimensions: int, text: str, vector: list[float]) -> None:
        if self.maxsize <= 0:
            return
        key = self._make_key(model, dimensions, text)
        vec = [float(x) for x in vector]
        with self._lock:
            is_new = key not in self._store
            self._store[key] = vec
            self._store.move_to_end(key)
            while len(self._store) > self.maxsize:
                self._store.popitem(last=False)
            if is_new and self._cache_path is not None:
                self._cache_path.parent.mkdir(parents=True, exist_ok=True)
                with self._cache_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"key": key, "vector": vec}) + "\n")

    def __len__(self) -> int:
        return len(self._store)


def _is_claude_model(model: str) -> bool:
    lower = model.strip().lower()
    return "claude" in lower or "anthropic" in lower


def _normalize_claude_model(model: str) -> str:
    stripped = model.strip()
    for prefix in ("aws/anthropic/", "azure/anthropic/", "anthropic/", "openai/"):
        if stripped.lower().startswith(prefix):
            return stripped[len(prefix) :]
    return stripped


def _is_gemini_model(model: str) -> bool:
    lower = model.strip().lower()
    return lower.startswith(("gemini-", "gemini/", "google/gemini-", "models/gemini-"))


def _normalize_gemini_model(model: str) -> str:
    stripped = model.strip()
    for prefix in ("google/", "models/", "gemini/"):
        if stripped.lower().startswith(prefix):
            return stripped[len(prefix) :]
    return stripped


def _extract_text_content(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "\n".join(p for p in parts if p)
    return str(content)


def _safe_json_object(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw or not str(raw).strip():
        return {}
    try:
        parsed = json.loads(str(raw))
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except Exception:
        return {}


def _merge_consecutive_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for msg in messages:
        role = msg["role"]
        content = msg["content"]
        blocks = (
            [{"type": "text", "text": content}]
            if isinstance(content, str)
            else list(content)
        )
        if merged and merged[-1]["role"] == role:
            prev = merged[-1]["content"]
            prev_blocks = (
                [{"type": "text", "text": prev}] if isinstance(prev, str) else list(prev)
            )
            merged[-1]["content"] = [*prev_blocks, *blocks]
        else:
            merged.append({"role": role, "content": blocks})
    return merged


def _openai_to_anthropic_payload(
    payload: dict[str, Any],
    *,
    effort: str,
    relax_tool_choice: bool,
    enable_prompt_caching: bool = True,
) -> dict[str, Any]:
    model = _normalize_claude_model(str(payload.get("model") or ""))
    raw_max = payload.get("max_completion_tokens") or payload.get("max_tokens") or 8192
    max_tokens = min(max(int(raw_max), 4096), 16384)

    system_parts: list[str] = []
    anthropic_msgs: list[dict[str, Any]] = []

    for msg in payload.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "")
        if role in {"system", "developer"}:
            txt = _extract_text_content(msg.get("content"))
            if txt:
                system_parts.append(txt)
        elif role == "user":
            txt = _extract_text_content(msg.get("content"))
            anthropic_msgs.append({"role": "user", "content": txt or " "})
        elif role == "assistant":
            blocks: list[dict[str, Any]] = []
            txt = _extract_text_content(msg.get("content"))
            if txt:
                blocks.append({"type": "text", "text": txt})
            for tc in msg.get("tool_calls") or []:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": str(tc.get("id") or f"toolu_{uuid.uuid4().hex[:12]}"),
                        "name": str(fn.get("name") or ""),
                        "input": _safe_json_object(fn.get("arguments")),
                    }
                )
            if blocks:
                anthropic_msgs.append({"role": "assistant", "content": blocks})
        elif role == "tool":
            tool_id = str(msg.get("tool_call_id") or "")
            txt = _extract_text_content(msg.get("content"))
            anthropic_msgs.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": tool_id,
                            "content": txt,
                        }
                    ],
                }
            )

    response_format = payload.get("response_format")
    if isinstance(response_format, dict) and response_format.get("type") == "json_object":
        system_parts.append("Respond with valid JSON only.")

    system_text = "\n\n".join(p for p in system_parts if p).strip()
    merged_msgs = _merge_consecutive_messages(anthropic_msgs)
    if not merged_msgs:
        merged_msgs = [{"role": "user", "content": [{"type": "text", "text": system_text or " "}]}]
        system_text = ""

    if len(merged_msgs) >= 2 and enable_prompt_caching:
        penultimate_blocks = merged_msgs[-2].get("content")
        if isinstance(penultimate_blocks, list) and penultimate_blocks:
            last_blk = dict(penultimate_blocks[-1])
            last_blk["cache_control"] = {"type": "ephemeral"}
            penultimate_blocks[-1] = last_blk

    body: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": merged_msgs,
    }
    if system_text:
        if enable_prompt_caching:
            body["system"] = [
                {
                    "type": "text",
                    "text": system_text,
                    "cache_control": {"type": "ephemeral"},
                }
            ]
        else:
            body["system"] = system_text
    if effort:
        body["output_config"] = {"effort": effort}

    stop = payload.get("stop")
    if isinstance(stop, str) and stop:
        body["stop_sequences"] = [stop]
    elif isinstance(stop, list) and stop:
        body["stop_sequences"] = [str(s) for s in stop if str(s)]

    raw_tools = payload.get("tools") or []
    tool_choice = payload.get("tool_choice")
    if raw_tools and tool_choice != "none":
        tools_out: list[dict[str, Any]] = []
        for t in raw_tools:
            if not isinstance(t, dict):
                continue
            fn = t.get("function") if t.get("type") == "function" else t
            if not isinstance(fn, dict) or not fn.get("name"):
                continue
            tools_out.append(
                {
                    "name": fn["name"],
                    "description": fn.get("description") or "",
                    "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
                }
            )
        if tools_out:
            if enable_prompt_caching:
                tools_out[-1] = {
                    **tools_out[-1],
                    "cache_control": {"type": "ephemeral"},
                }
            body["tools"] = tools_out
            if tool_choice == "auto":
                body["tool_choice"] = {"type": "auto"}
            elif not relax_tool_choice:
                if tool_choice == "required":
                    body["tool_choice"] = {"type": "any"}
                elif isinstance(tool_choice, dict) and isinstance(
                    tool_choice.get("function"), dict
                ):
                    body["tool_choice"] = {
                        "type": "tool",
                        "name": tool_choice["function"]["name"],
                    }

    return body


def _anthropic_to_openai_response(
    anth_data: dict[str, Any],
    *,
    requested_model: str,
) -> dict[str, Any]:
    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []

    for block in anth_data.get("content") or []:
        if not isinstance(block, dict):
            continue
        btype = block.get("type")
        if btype == "text":
            text_parts.append(str(block.get("text") or ""))
        elif btype == "tool_use":
            tool_calls.append(
                {
                    "id": str(block.get("id") or f"call_{uuid.uuid4().hex[:12]}"),
                    "type": "function",
                    "function": {
                        "name": str(block.get("name") or ""),
                        "arguments": json.dumps(block.get("input") or {}),
                    },
                }
            )

    stop_reason = str(anth_data.get("stop_reason") or "end_turn")
    if stop_reason == "tool_use" or tool_calls:
        finish_reason = "tool_calls"
    elif stop_reason == "max_tokens":
        finish_reason = "length"
    else:
        finish_reason = "stop"

    message: dict[str, Any] = {
        "role": "assistant",
        "content": "\n".join(text_parts) if text_parts else (None if tool_calls else ""),
    }
    if tool_calls:
        message["tool_calls"] = tool_calls

    usage = anth_data.get("usage") or {}
    raw_in = int(usage.get("input_tokens") or 0)
    cache_create = int(usage.get("cache_creation_input_tokens") or 0)
    cache_read = int(usage.get("cache_read_input_tokens") or 0)
    in_tok = raw_in + cache_create + cache_read
    out_tok = int(usage.get("output_tokens") or 0)

    return {
        "id": str(anth_data.get("id") or f"chatcmpl-{uuid.uuid4().hex[:12]}"),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": requested_model,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": in_tok,
            "completion_tokens": out_tok,
            "total_tokens": in_tok + out_tok,
            "prompt_tokens_details": {
                "cached_tokens": cache_read,
            },
        },
    }


def _openai_response_to_sse_bytes(oai_resp: dict[str, Any]) -> list[bytes]:
    choice = oai_resp["choices"][0]
    msg = choice["message"]
    cid = oai_resp["id"]
    created = oai_resp["created"]
    model = oai_resp["model"]

    delta: dict[str, Any] = {"role": "assistant"}
    if msg.get("content") is not None:
        delta["content"] = msg["content"]
    if msg.get("tool_calls"):
        delta["tool_calls"] = [
            {"index": idx, **tc} for idx, tc in enumerate(msg["tool_calls"])
        ]

    chunk_1 = {
        "id": cid,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
    }
    chunk_2 = {
        "id": cid,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": {}, "finish_reason": choice["finish_reason"]}],
    }
    return [
        f"data: {json.dumps(chunk_1)}\n\n".encode("utf-8"),
        f"data: {json.dumps(chunk_2)}\n\n".encode("utf-8"),
        b"data: [DONE]\n\n",
    ]


def _format_oai_sse_chunk(
    *,
    cid: str,
    created: int,
    model: str,
    delta: dict[str, Any],
    finish_reason: str | None = None,
    usage: dict[str, Any] | None = None,
) -> bytes:
    chunk: dict[str, Any] = {
        "id": cid,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }
    if usage is not None:
        chunk["usage"] = usage
    return f"data: {json.dumps(chunk)}\n\n".encode("utf-8")


async def _translate_anthropic_sse_stream(
    resp: httpx.Response,
    *,
    requested_model: str,
    include_usage: bool = False,
):
    """Incrementally translate native Anthropic SSE events into OpenAI SSE chunks."""
    cid = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())
    stop_reason = "end_turn"
    saw_tool_calls = False
    emitted_role = False

    block_types: dict[int, str] = {}
    tool_index_by_block: dict[int, int] = {}
    tool_has_args: dict[int, bool] = {}
    next_tool_idx = 0

    raw_in = 0
    cache_create = 0
    cache_read = 0
    out_tok = 0

    try:
        async for raw_line in resp.aiter_lines():
            line = raw_line.strip()
            if not line or not line.startswith("data:"):
                continue
            data_str = line[len("data:") :].strip()
            if not data_str or data_str == "[DONE]":
                continue
            try:
                evt = json.loads(data_str)
            except Exception:
                continue
            if not isinstance(evt, dict):
                continue

            etype = str(evt.get("type") or "")
            if etype == "message_start":
                msg = evt.get("message") or {}
                if isinstance(msg, dict) and msg.get("id"):
                    cid = str(msg["id"])
                u = (msg.get("usage") if isinstance(msg, dict) else None) or {}
                if isinstance(u, dict):
                    raw_in = int(u.get("input_tokens") or raw_in)
                    cache_create = int(u.get("cache_creation_input_tokens") or cache_create)
                    cache_read = int(u.get("cache_read_input_tokens") or cache_read)
                    out_tok = int(u.get("output_tokens") or out_tok)
                if not emitted_role:
                    emitted_role = True
                    yield _format_oai_sse_chunk(
                        cid=cid,
                        created=created,
                        model=requested_model,
                        delta={"role": "assistant"},
                    )

            elif etype == "content_block_start":
                bidx = int(evt.get("index") or 0)
                cb = evt.get("content_block") or {}
                if not isinstance(cb, dict):
                    continue
                btype = str(cb.get("type") or "")
                block_types[bidx] = btype
                if not emitted_role:
                    emitted_role = True
                    yield _format_oai_sse_chunk(
                        cid=cid,
                        created=created,
                        model=requested_model,
                        delta={"role": "assistant"},
                    )
                if btype == "tool_use":
                    t_idx = next_tool_idx
                    next_tool_idx += 1
                    tool_index_by_block[bidx] = t_idx
                    tool_has_args[bidx] = False
                    saw_tool_calls = True
                    yield _format_oai_sse_chunk(
                        cid=cid,
                        created=created,
                        model=requested_model,
                        delta={
                            "tool_calls": [
                                {
                                    "index": t_idx,
                                    "id": str(cb.get("id") or f"call_{uuid.uuid4().hex[:12]}"),
                                    "type": "function",
                                    "function": {
                                        "name": str(cb.get("name") or ""),
                                        "arguments": "",
                                    },
                                }
                            ]
                        },
                    )
                elif btype == "text":
                    init_txt = str(cb.get("text") or "")
                    if init_txt:
                        yield _format_oai_sse_chunk(
                            cid=cid,
                            created=created,
                            model=requested_model,
                            delta={"content": init_txt},
                        )

            elif etype == "content_block_delta":
                bidx = int(evt.get("index") or 0)
                d = evt.get("delta") or {}
                if not isinstance(d, dict):
                    continue
                dtype = str(d.get("type") or "")
                if dtype == "text_delta":
                    txt = str(d.get("text") or "")
                    if txt:
                        yield _format_oai_sse_chunk(
                            cid=cid,
                            created=created,
                            model=requested_model,
                            delta={"content": txt},
                        )
                elif dtype == "input_json_delta":
                    partial = str(d.get("partial_json") or "")
                    if partial:
                        t_idx = tool_index_by_block.get(bidx, 0)
                        tool_has_args[bidx] = True
                        yield _format_oai_sse_chunk(
                            cid=cid,
                            created=created,
                            model=requested_model,
                            delta={
                                "tool_calls": [
                                    {
                                        "index": t_idx,
                                        "function": {"arguments": partial},
                                    }
                                ]
                            },
                        )

            elif etype == "content_block_stop":
                bidx = int(evt.get("index") or 0)
                if block_types.get(bidx) == "tool_use" and not tool_has_args.get(bidx, False):
                    t_idx = tool_index_by_block.get(bidx, 0)
                    tool_has_args[bidx] = True
                    yield _format_oai_sse_chunk(
                        cid=cid,
                        created=created,
                        model=requested_model,
                        delta={
                            "tool_calls": [
                                {
                                    "index": t_idx,
                                    "function": {"arguments": "{}"},
                                }
                            ]
                        },
                    )

            elif etype == "message_delta":
                md = evt.get("delta") or {}
                if isinstance(md, dict) and md.get("stop_reason"):
                    stop_reason = str(md["stop_reason"])
                u = evt.get("usage") or {}
                if isinstance(u, dict):
                    if u.get("input_tokens") is not None:
                        raw_in = int(u["input_tokens"])
                    if u.get("cache_creation_input_tokens") is not None:
                        cache_create = int(u["cache_creation_input_tokens"])
                    if u.get("cache_read_input_tokens") is not None:
                        cache_read = int(u["cache_read_input_tokens"])
                    if u.get("output_tokens") is not None:
                        out_tok = int(u["output_tokens"])

        if stop_reason == "tool_use" or saw_tool_calls:
            finish_reason = "tool_calls"
        elif stop_reason == "max_tokens":
            finish_reason = "length"
        else:
            finish_reason = "stop"

        total_in = raw_in + cache_create + cache_read
        usage_obj = (
            {
                "prompt_tokens": total_in,
                "completion_tokens": out_tok,
                "total_tokens": total_in + out_tok,
                "prompt_tokens_details": {"cached_tokens": cache_read},
            }
            if include_usage
            else None
        )
        yield _format_oai_sse_chunk(
            cid=cid,
            created=created,
            model=requested_model,
            delta={},
            finish_reason=finish_reason,
            usage=usage_obj,
        )
        yield b"data: [DONE]\n\n"
    finally:
        await resp.aclose()


_GEMINI_UNSUPPORTED_SCHEMA_KEYS = {
    "$schema",
    "additionalProperties",
    "additional_properties",
    "default",
    "title",
}


def _sanitize_gemini_schema(schema: Any) -> Any:
    if isinstance(schema, dict):
        cleaned: dict[str, Any] = {}
        for k, v in schema.items():
            if k in _GEMINI_UNSUPPORTED_SCHEMA_KEYS:
                continue
            cleaned[k] = _sanitize_gemini_schema(v)
        return cleaned
    if isinstance(schema, list):
        return [_sanitize_gemini_schema(item) for item in schema]
    return schema


def _merge_consecutive_gemini_contents(
    contents: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for entry in contents:
        role = entry["role"]
        parts = list(entry.get("parts") or [])
        if merged and merged[-1]["role"] == role:
            merged[-1]["parts"] = [*merged[-1]["parts"], *parts]
        else:
            merged.append({"role": role, "parts": parts})
    return merged


def _openai_to_gemini_payload(payload: dict[str, Any]) -> dict[str, Any]:
    system_parts: list[str] = []
    raw_contents: list[dict[str, Any]] = []
    tool_name_by_id: dict[str, str] = {}

    for msg in payload.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "")
        if role in {"system", "developer"}:
            txt = _extract_text_content(msg.get("content"))
            if txt:
                system_parts.append(txt)
        elif role == "user":
            txt = _extract_text_content(msg.get("content"))
            raw_contents.append({"role": "user", "parts": [{"text": txt or " "}]})
        elif role == "assistant":
            parts: list[dict[str, Any]] = []
            txt = _extract_text_content(msg.get("content"))
            if txt:
                parts.append({"text": txt})
            for tc in msg.get("tool_calls") or []:
                if not isinstance(tc, dict):
                    continue
                tc_id = str(tc.get("id") or "")
                fn = tc.get("function") or {}
                fn_name = str(fn.get("name") or "")
                if tc_id and fn_name:
                    tool_name_by_id[tc_id] = fn_name
                parts.append(
                    {
                        "functionCall": {
                            "name": fn_name,
                            "args": _safe_json_object(fn.get("arguments")),
                        }
                    }
                )
            if parts:
                raw_contents.append({"role": "model", "parts": parts})
        elif role == "tool":
            tool_id = str(msg.get("tool_call_id") or "")
            fn_name = str(msg.get("name") or tool_name_by_id.get(tool_id) or "tool_result")
            raw_txt = _extract_text_content(msg.get("content"))
            parsed_obj = (
                _safe_json_object(raw_txt) if raw_txt.strip().startswith("{") else {}
            )
            resp_obj = parsed_obj if parsed_obj else {"result": raw_txt}
            raw_contents.append(
                {
                    "role": "user",
                    "parts": [
                        {
                            "functionResponse": {
                                "name": fn_name,
                                "response": resp_obj,
                            }
                        }
                    ],
                }
            )

    response_format = payload.get("response_format")
    is_json_mode = (
        isinstance(response_format, dict) and response_format.get("type") == "json_object"
    )
    if is_json_mode:
        system_parts.append("Respond with valid JSON only.")

    system_text = "\n\n".join(p for p in system_parts if p).strip()
    merged_contents = _merge_consecutive_gemini_contents(raw_contents)
    if not merged_contents:
        merged_contents = [{"role": "user", "parts": [{"text": system_text or " "}]}]
        system_text = ""

    body: dict[str, Any] = {"contents": merged_contents}
    if system_text:
        body["systemInstruction"] = {"parts": [{"text": system_text}]}

    gen_cfg: dict[str, Any] = {}
    raw_max = payload.get("max_completion_tokens") or payload.get("max_tokens")
    if raw_max is not None:
        gen_cfg["maxOutputTokens"] = int(raw_max)
    if payload.get("temperature") is not None:
        gen_cfg["temperature"] = float(payload["temperature"])
    if payload.get("top_p") is not None:
        gen_cfg["topP"] = float(payload["top_p"])
    stop = payload.get("stop")
    if isinstance(stop, str) and stop:
        gen_cfg["stopSequences"] = [stop]
    elif isinstance(stop, list) and stop:
        gen_cfg["stopSequences"] = [str(s) for s in stop if str(s)]
    if is_json_mode:
        gen_cfg["responseMimeType"] = "application/json"
    if gen_cfg:
        body["generationConfig"] = gen_cfg

    raw_tools = payload.get("tools") or []
    tool_choice = payload.get("tool_choice")
    if raw_tools:
        fn_decls: list[dict[str, Any]] = []
        for t in raw_tools:
            if not isinstance(t, dict):
                continue
            fn = t.get("function") if t.get("type") == "function" else t
            if not isinstance(fn, dict) or not fn.get("name"):
                continue
            params = _sanitize_gemini_schema(
                fn.get("parameters") or {"type": "object", "properties": {}}
            )
            fn_decls.append(
                {
                    "name": str(fn["name"]),
                    "description": str(fn.get("description") or ""),
                    "parameters": params,
                }
            )
        if fn_decls:
            body["tools"] = [{"functionDeclarations": fn_decls}]
            if tool_choice == "none":
                body["toolConfig"] = {"functionCallingConfig": {"mode": "NONE"}}
            elif tool_choice == "auto":
                body["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
            elif tool_choice == "required":
                body["toolConfig"] = {"functionCallingConfig": {"mode": "ANY"}}
            elif isinstance(tool_choice, dict) and isinstance(
                tool_choice.get("function"), dict
            ):
                chosen_name = str(tool_choice["function"].get("name") or "")
                if chosen_name:
                    body["toolConfig"] = {
                        "functionCallingConfig": {
                            "mode": "ANY",
                            "allowedFunctionNames": [chosen_name],
                        }
                    }

    return body


def _gemini_to_openai_response(
    gem_data: dict[str, Any],
    *,
    requested_model: str,
) -> dict[str, Any]:
    candidates = gem_data.get("candidates") or []
    cand = candidates[0] if candidates and isinstance(candidates[0], dict) else {}
    content_obj = cand.get("content") or {}
    parts = content_obj.get("parts") or [] if isinstance(content_obj, dict) else []

    text_parts: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    for part in parts:
        if not isinstance(part, dict) or part.get("thought") is True:
            continue
        fc = part.get("functionCall")
        if isinstance(fc, dict):
            tool_calls.append(
                {
                    "id": str(fc.get("id") or f"call_{uuid.uuid4().hex[:12]}"),
                    "type": "function",
                    "function": {
                        "name": str(fc.get("name") or ""),
                        "arguments": json.dumps(fc.get("args") or {}),
                    },
                }
            )
        elif "text" in part:
            text_parts.append(str(part.get("text") or ""))

    gem_finish = str(cand.get("finishReason") or "STOP").upper()
    if tool_calls:
        finish_reason = "tool_calls"
    elif gem_finish == "MAX_TOKENS":
        finish_reason = "length"
    else:
        finish_reason = "stop"

    message: dict[str, Any] = {
        "role": "assistant",
        "content": "\n".join(text_parts) if text_parts else (None if tool_calls else ""),
    }
    if tool_calls:
        message["tool_calls"] = tool_calls

    usage = gem_data.get("usageMetadata") or {}
    in_tok = int(usage.get("promptTokenCount") or 0)
    out_tok = int(usage.get("candidatesTokenCount") or 0)
    total_tok = int(usage.get("totalTokenCount") or (in_tok + out_tok))
    cached_tok = int(usage.get("cachedContentTokenCount") or 0)

    return {
        "id": str(gem_data.get("responseId") or f"chatcmpl-{uuid.uuid4().hex[:12]}"),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": requested_model,
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": finish_reason,
            }
        ],
        "usage": {
            "prompt_tokens": in_tok,
            "completion_tokens": out_tok,
            "total_tokens": total_tok,
            "prompt_tokens_details": {
                "cached_tokens": cached_tok,
            },
        },
    }


async def _translate_gemini_sse_stream(
    resp: httpx.Response,
    *,
    requested_model: str,
    include_usage: bool = False,
):
    """Incrementally translate native Google Gemini SSE events into OpenAI SSE chunks."""
    cid = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    created = int(time.time())
    gem_finish = "STOP"
    saw_tool_calls = False
    emitted_role = False
    next_tool_idx = 0

    in_tok = 0
    out_tok = 0
    total_tok = 0
    cached_tok = 0

    try:
        async for raw_line in resp.aiter_lines():
            line = raw_line.strip()
            if not line or not line.startswith("data:"):
                continue
            data_str = line[len("data:") :].strip()
            if not data_str or data_str == "[DONE]":
                continue
            try:
                evt = json.loads(data_str)
            except Exception:
                continue
            if not isinstance(evt, dict):
                continue

            if evt.get("responseId"):
                cid = str(evt["responseId"])

            usage = evt.get("usageMetadata")
            if isinstance(usage, dict):
                if usage.get("promptTokenCount") is not None:
                    in_tok = int(usage["promptTokenCount"])
                if usage.get("candidatesTokenCount") is not None:
                    out_tok = int(usage["candidatesTokenCount"])
                if usage.get("totalTokenCount") is not None:
                    total_tok = int(usage["totalTokenCount"])
                if usage.get("cachedContentTokenCount") is not None:
                    cached_tok = int(usage["cachedContentTokenCount"])

            if not emitted_role:
                emitted_role = True
                yield _format_oai_sse_chunk(
                    cid=cid,
                    created=created,
                    model=requested_model,
                    delta={"role": "assistant"},
                )

            candidates = evt.get("candidates") or []
            cand = candidates[0] if candidates and isinstance(candidates[0], dict) else {}
            if cand.get("finishReason"):
                gem_finish = str(cand["finishReason"]).upper()

            content_obj = cand.get("content") or {}
            parts = content_obj.get("parts") or [] if isinstance(content_obj, dict) else []
            for part in parts:
                if not isinstance(part, dict) or part.get("thought") is True:
                    continue
                fc = part.get("functionCall")
                if isinstance(fc, dict):
                    t_idx = next_tool_idx
                    next_tool_idx += 1
                    saw_tool_calls = True
                    yield _format_oai_sse_chunk(
                        cid=cid,
                        created=created,
                        model=requested_model,
                        delta={
                            "tool_calls": [
                                {
                                    "index": t_idx,
                                    "id": str(
                                        fc.get("id") or f"call_{uuid.uuid4().hex[:12]}"
                                    ),
                                    "type": "function",
                                    "function": {
                                        "name": str(fc.get("name") or ""),
                                        "arguments": json.dumps(fc.get("args") or {}),
                                    },
                                }
                            ]
                        },
                    )
                elif "text" in part:
                    txt = str(part.get("text") or "")
                    if txt:
                        yield _format_oai_sse_chunk(
                            cid=cid,
                            created=created,
                            model=requested_model,
                            delta={"content": txt},
                        )

        if saw_tool_calls:
            finish_reason = "tool_calls"
        elif gem_finish == "MAX_TOKENS":
            finish_reason = "length"
        else:
            finish_reason = "stop"

        usage_obj = (
            {
                "prompt_tokens": in_tok,
                "completion_tokens": out_tok,
                "total_tokens": total_tok or (in_tok + out_tok),
                "prompt_tokens_details": {"cached_tokens": cached_tok},
            }
            if include_usage
            else None
        )
        yield _format_oai_sse_chunk(
            cid=cid,
            created=created,
            model=requested_model,
            delta={},
            finish_reason=finish_reason,
            usage=usage_obj,
        )
        yield b"data: [DONE]\n\n"
    finally:
        await resp.aclose()


async def _embed_with_openai(
    client: httpx.AsyncClient,
    settings: Settings,
    texts: list[str],
    cache: EmbeddingLRUCache | None = None,
) -> list[list[float]]:
    embed_base_url, embed_api_key = _resolve_embed_endpoint(settings)
    if not _is_openai_endpoint_configured(
        embed_base_url,
        embed_api_key,
        allow_keyless_local=settings.allow_keyless_local_openai,
    ):
        raise HTTPException(
            status_code=500,
            detail="OPENAI_API_KEY is not configured or still set to placeholder in model-gateway.",
        )

    if not texts:
        return []

    model = settings.openai_embed_model
    dims = settings.embed_dimensions
    resolved: list[list[float] | None] = [None] * len(texts)
    missing_texts: list[str] = []
    missing_slots: dict[str, list[int]] = {}

    for idx, txt in enumerate(texts):
        cached_vec = cache.get(model, dims, txt) if cache is not None else None
        if cached_vec is not None:
            resolved[idx] = cached_vec
        else:
            if txt not in missing_slots:
                missing_slots[txt] = []
                missing_texts.append(txt)
            missing_slots[txt].append(idx)

    if missing_texts:
        url = f"{embed_base_url.rstrip('/')}/embeddings"
        headers = _build_openai_headers(embed_api_key)
        req_body = {
            "model": model,
            "input": missing_texts,
            "dimensions": dims,
            "encoding_format": "float",
        }
        resp = await client.post(url, json=req_body, headers=headers)
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail=resp.text)

        data = resp.json()
        items = sorted(data.get("data", []), key=lambda item: int(item["index"]))
        if len(items) != len(missing_texts):
            raise HTTPException(
                status_code=502,
                detail=f"Expected {len(missing_texts)} embeddings, received {len(items)}.",
            )
        for txt, item in zip(missing_texts, items):
            vec = list(item["embedding"])
            if cache is not None:
                cache.put(model, dims, txt, vec)
            for slot in missing_slots[txt]:
                resolved[slot] = vec

    return [vec if vec is not None else [] for vec in resolved]


def _cosine_scores(query_vec: list[float], doc_vecs: list[list[float]]) -> list[float]:
    q = np.asarray(query_vec, dtype=np.float64)
    q_norm = float(np.linalg.norm(q))
    if q_norm == 0.0:
        return [0.0] * len(doc_vecs)

    scores: list[float] = []
    for vec in doc_vecs:
        d = np.asarray(vec, dtype=np.float64)
        d_norm = float(np.linalg.norm(d))
        if d_norm == 0.0:
            scores.append(0.0)
        else:
            scores.append(float(np.dot(q, d) / (q_norm * d_norm)))
    return scores


def create_app(
    settings: Settings | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    cfg = settings or Settings()
    owns_client = http_client is None

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        if owns_client:
            application.state.http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(cfg.gateway_request_timeout_s)
            )
        else:
            application.state.http_client = http_client
        try:
            yield
        finally:
            if owns_client:
                await application.state.http_client.aclose()

    application = FastAPI(title="ChartSpec Model Gateway", lifespan=lifespan)
    embedding_cache = EmbeddingLRUCache(
        maxsize=cfg.embed_cache_maxsize,
        cache_path=cfg.embed_cache_path,
    )
    application.state.embedding_cache = embedding_cache

    def _get_client(request: Request) -> httpx.AsyncClient:
        return request.app.state.http_client

    @application.get("/health")
    async def health() -> dict[str, Any]:
        chat_base_url, chat_api_key = _resolve_chat_endpoint(cfg)
        embed_base_url, embed_api_key = _resolve_embed_endpoint(cfg)
        chat_configured = _is_openai_endpoint_configured(
            chat_base_url,
            chat_api_key,
            allow_keyless_local=cfg.allow_keyless_local_openai,
        )
        embed_configured = _is_openai_endpoint_configured(
            embed_base_url,
            embed_api_key,
            allow_keyless_local=cfg.allow_keyless_local_openai,
        )
        return {
            "status": "ok",
            "embed_model": cfg.openai_embed_model,
            "embed_dimensions": cfg.embed_dimensions,
            "anthropic_reasoning_effort": cfg.anthropic_reasoning_effort,
            "openai_configured": chat_configured or embed_configured,
            "openai_chat_configured": chat_configured,
            "openai_embed_configured": embed_configured,
            "chat_base_url": chat_base_url,
            "embed_base_url": embed_base_url,
            "embed_cache_hits": embedding_cache.hits,
            "embed_cache_misses": embedding_cache.misses,
            "embed_cache_size": len(embedding_cache),
            "anthropic_configured": _is_valid_api_key(cfg.anthropic_api_key),
            "gemini_configured": _is_valid_api_key(cfg.gemini_api_key),
        }

    @application.post("/v1/embeddings")
    async def embeddings(request: Request) -> Response:
        embed_base_url, embed_api_key = _resolve_embed_endpoint(cfg)
        if not _is_openai_endpoint_configured(
            embed_base_url,
            embed_api_key,
            allow_keyless_local=cfg.allow_keyless_local_openai,
        ):
            raise HTTPException(
                status_code=500,
                detail=(
                    "OPENAI_API_KEY is not configured or still set to placeholder "
                    "in model-gateway."
                ),
            )

        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Request body must be a JSON object.")

        raw_input = payload.get("input")
        encoding_fmt = str(payload.get("encoding_format") or "float").lower()
        is_text_input = isinstance(raw_input, str) or (
            isinstance(raw_input, list)
            and bool(raw_input)
            and all(isinstance(x, str) for x in raw_input)
        )
        if is_text_input and encoding_fmt == "float":
            texts = [raw_input] if isinstance(raw_input, str) else list(raw_input)
            vectors = await _embed_with_openai(
                _get_client(request),
                cfg,
                texts,
                cache=embedding_cache,
            )
            return JSONResponse(
                {
                    "object": "list",
                    "data": [
                        {"object": "embedding", "index": idx, "embedding": vec}
                        for idx, vec in enumerate(vectors)
                    ],
                    "model": cfg.openai_embed_model,
                    "usage": {"prompt_tokens": 0, "total_tokens": 0},
                }
            )

        forward_body = {
            k: v
            for k, v in payload.items()
            if k not in {"input_type", "truncate", "modality"}
        }
        forward_body["model"] = cfg.openai_embed_model
        forward_body["dimensions"] = cfg.embed_dimensions

        url = f"{embed_base_url.rstrip('/')}/embeddings"
        headers = _build_openai_headers(embed_api_key)
        resp = await _get_client(request).post(url, json=forward_body, headers=headers)
        return Response(
            content=resp.content,
            status_code=resp.status_code,
            media_type=resp.headers.get("content-type", "application/json"),
        )

    @application.post("/v1/rerank")
    async def rerank_v1(request: Request) -> JSONResponse:
        payload = await request.json()
        query = str(payload.get("query") or "")
        documents = [str(d) for d in (payload.get("documents") or [])]
        top_n = payload.get("top_n")

        if not documents:
            return JSONResponse({"results": []})

        vectors = await _embed_with_openai(
            _get_client(request),
            cfg,
            [query, *documents],
            cache=embedding_cache,
        )
        scores = _cosine_scores(vectors[0], vectors[1:])
        ranked = sorted(
            ({"index": i, "relevance_score": score} for i, score in enumerate(scores)),
            key=lambda item: (-item["relevance_score"], item["index"]),
        )
        if isinstance(top_n, int) and top_n >= 0:
            ranked = ranked[:top_n]
        return JSONResponse({"results": ranked})

    @application.post("/v1/reranking")
    @application.post("/v1/ranking")
    async def rerank_nim(request: Request) -> JSONResponse:
        payload = await request.json()
        raw_query = payload.get("query")
        query_text = (
            str(raw_query.get("text") or "")
            if isinstance(raw_query, dict)
            else str(raw_query or "")
        )
        passages = payload.get("passages") or []
        documents = [
            str(p.get("text") or "") if isinstance(p, dict) else str(p) for p in passages
        ]

        if not documents:
            return JSONResponse({"rankings": []})

        vectors = await _embed_with_openai(
            _get_client(request),
            cfg,
            [query_text, *documents],
            cache=embedding_cache,
        )
        scores = _cosine_scores(vectors[0], vectors[1:])
        ranked = sorted(
            ({"index": i, "logit": score} for i, score in enumerate(scores)),
            key=lambda item: (-item["logit"], item["index"]),
        )
        return JSONResponse({"rankings": ranked})

    @application.post("/v1/chat/completions")
    async def chat_completions(request: Request) -> Response:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Request body must be a JSON object.")

        model = str(payload.get("model") or "")
        if model.strip().lower() in {"fast", "gateway/fast"} and cfg.gateway_fast_model.strip():
            model = cfg.gateway_fast_model.strip()
            payload = {**payload, "model": model}
        client = _get_client(request)

        if _is_claude_model(model):
            if not _is_valid_api_key(cfg.anthropic_api_key):
                raise HTTPException(
                    status_code=500,
                    detail=(
                        "ANTHROPIC_API_KEY is not configured or still set to placeholder "
                        "in model-gateway."
                    ),
                )
            url = f"{cfg.anthropic_base_url.rstrip('/')}/messages"
            headers = {
                "x-api-key": cfg.anthropic_api_key,
                "anthropic-version": cfg.anthropic_version,
                "Content-Type": "application/json",
            }
            anth_body = _openai_to_anthropic_payload(
                payload,
                effort=cfg.anthropic_reasoning_effort,
                relax_tool_choice=cfg.anthropic_relax_tool_choice,
                enable_prompt_caching=cfg.anthropic_prompt_caching,
            )
            if payload.get("stream"):
                stream_anth_body = {**anth_body, "stream": True}
                req = client.build_request("POST", url, json=stream_anth_body, headers=headers)
                resp = await client.send(req, stream=True)
                if resp.status_code >= 400:
                    body_bytes = await resp.aread()
                    await resp.aclose()
                    return Response(
                        content=body_bytes,
                        status_code=resp.status_code,
                        media_type=resp.headers.get("content-type", "application/json"),
                    )

                ctype = resp.headers.get("content-type", "").lower()
                if "text/event-stream" in ctype:
                    stream_opts = payload.get("stream_options") or {}
                    include_usage = bool(
                        isinstance(stream_opts, dict) and stream_opts.get("include_usage")
                    )
                    return StreamingResponse(
                        _translate_anthropic_sse_stream(
                            resp,
                            requested_model=model,
                            include_usage=include_usage,
                        ),
                        status_code=200,
                        media_type="text/event-stream",
                    )

                # Fallback when an upstream mock returns non-SSE JSON for stream=True
                raw_bytes = await resp.aread()
                await resp.aclose()
                oai_resp = _anthropic_to_openai_response(
                    json.loads(raw_bytes.decode("utf-8")),
                    requested_model=model,
                )
                chunks = _openai_response_to_sse_bytes(oai_resp)

                async def iter_translated_sse():
                    for c in chunks:
                        yield c

                return StreamingResponse(
                    iter_translated_sse(),
                    status_code=200,
                    media_type="text/event-stream",
                )

            resp = await client.post(url, json=anth_body, headers=headers)
            if resp.status_code >= 400:
                return Response(
                    content=resp.content,
                    status_code=resp.status_code,
                    media_type=resp.headers.get("content-type", "application/json"),
                )
            oai_resp = _anthropic_to_openai_response(resp.json(), requested_model=model)
            return JSONResponse(oai_resp)

        if _is_gemini_model(model):
            if not _is_valid_api_key(cfg.gemini_api_key):
                raise HTTPException(
                    status_code=500,
                    detail=(
                        "GEMINI_API_KEY is not configured or still set to placeholder "
                        "in model-gateway."
                    ),
                )
            norm_gem_model = _normalize_gemini_model(model)
            base_gem = cfg.gemini_base_url.rstrip("/")
            headers = {
                "x-goog-api-key": cfg.gemini_api_key,
                "Content-Type": "application/json",
            }
            gem_body = _openai_to_gemini_payload(payload)
            if payload.get("stream"):
                stream_url = f"{base_gem}/models/{norm_gem_model}:streamGenerateContent?alt=sse"
                req = client.build_request("POST", stream_url, json=gem_body, headers=headers)
                resp = await client.send(req, stream=True)
                if resp.status_code >= 400:
                    body_bytes = await resp.aread()
                    await resp.aclose()
                    return Response(
                        content=body_bytes,
                        status_code=resp.status_code,
                        media_type=resp.headers.get("content-type", "application/json"),
                    )

                ctype = resp.headers.get("content-type", "").lower()
                if "text/event-stream" in ctype:
                    stream_opts = payload.get("stream_options") or {}
                    include_usage = bool(
                        isinstance(stream_opts, dict) and stream_opts.get("include_usage")
                    )
                    return StreamingResponse(
                        _translate_gemini_sse_stream(
                            resp,
                            requested_model=model,
                            include_usage=include_usage,
                        ),
                        status_code=200,
                        media_type="text/event-stream",
                    )

                raw_bytes = await resp.aread()
                await resp.aclose()
                oai_resp = _gemini_to_openai_response(
                    json.loads(raw_bytes.decode("utf-8")),
                    requested_model=model,
                )
                chunks = _openai_response_to_sse_bytes(oai_resp)

                async def iter_translated_gemini_sse():
                    for c in chunks:
                        yield c

                return StreamingResponse(
                    iter_translated_gemini_sse(),
                    status_code=200,
                    media_type="text/event-stream",
                )

            url = f"{base_gem}/models/{norm_gem_model}:generateContent"
            resp = await client.post(url, json=gem_body, headers=headers)
            if resp.status_code >= 400:
                return Response(
                    content=resp.content,
                    status_code=resp.status_code,
                    media_type=resp.headers.get("content-type", "application/json"),
                )
            oai_resp = _gemini_to_openai_response(resp.json(), requested_model=model)
            return JSONResponse(oai_resp)

        chat_base_url, chat_api_key = _resolve_chat_endpoint(cfg)
        if not _is_openai_endpoint_configured(
            chat_base_url,
            chat_api_key,
            allow_keyless_local=cfg.allow_keyless_local_openai,
        ):
            raise HTTPException(
                status_code=500,
                detail=(
                    "OPENAI_API_KEY is not configured or still set to placeholder "
                    "in model-gateway."
                ),
            )
        url = f"{chat_base_url.rstrip('/')}/chat/completions"
        headers = _build_openai_headers(chat_api_key)
        forward_body = dict(payload)
        if model:
            forward_body["model"] = model

        if forward_body.get("stream"):
            req = client.build_request("POST", url, json=forward_body, headers=headers)
            resp = await client.send(req, stream=True)
            if resp.status_code >= 400:
                body_bytes = await resp.aread()
                await resp.aclose()
                return Response(
                    content=body_bytes,
                    status_code=resp.status_code,
                    media_type=resp.headers.get("content-type", "application/json"),
                )

            async def iter_sse():
                try:
                    async for chunk in resp.aiter_bytes():
                        yield chunk
                finally:
                    await resp.aclose()

            return StreamingResponse(
                iter_sse(),
                status_code=resp.status_code,
                media_type=resp.headers.get("content-type", "text/event-stream"),
            )

        resp = await client.post(url, json=forward_body, headers=headers)
        return Response(
            content=resp.content,
            status_code=resp.status_code,
            media_type=resp.headers.get("content-type", "application/json"),
        )

    return application


app = create_app()
