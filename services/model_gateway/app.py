"""Local OpenAI + Claude model gateway for NVIDIA Auto Ontology.

Provides:
- /v1/chat/completions:
  - OpenAI models -> forwarded to OpenAI /v1/chat/completions
  - Claude models -> translated to native Anthropic /v1/messages with
    output_config.effort (default "medium"), tool_use/tool_result round-trip,
    and OpenAI chat.completion / SSE chunk responses.
- /v1/embeddings: injects OpenAI dimensions=2048 to match pgvector halfvec(2048)
- /v1/rerank, /v1/reranking, /v1/ranking: cosine-similarity rerank shim over 2048-d embeddings
"""

from __future__ import annotations

import json
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

import httpx
import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    openai_api_key: str = ""
    anthropic_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    anthropic_base_url: str = "https://api.anthropic.com/v1"
    openai_embed_model: str = "text-embedding-3-large"
    embed_dimensions: int = 2048
    anthropic_reasoning_effort: str = "medium"
    anthropic_version: str = "2023-06-01"
    anthropic_relax_tool_choice: bool = True
    gateway_request_timeout_s: float = 180.0


def _is_claude_model(model: str) -> bool:
    lower = model.strip().lower()
    return "claude" in lower or "anthropic" in lower


def _normalize_claude_model(model: str) -> str:
    stripped = model.strip()
    for prefix in ("aws/anthropic/", "azure/anthropic/", "anthropic/", "openai/"):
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

    body: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": merged_msgs,
    }
    if system_text:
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
    in_tok = int(usage.get("input_tokens") or 0)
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


async def _embed_with_openai(
    client: httpx.AsyncClient,
    settings: Settings,
    texts: list[str],
) -> list[list[float]]:
    if not settings.openai_api_key:
        raise HTTPException(
            status_code=500,
            detail="OPENAI_API_KEY is not configured in model-gateway.",
        )

    url = f"{settings.openai_base_url.rstrip('/')}/embeddings"
    headers = {
        "Authorization": f"Bearer {settings.openai_api_key}",
        "Content-Type": "application/json",
    }
    req_body = {
        "model": settings.openai_embed_model,
        "input": texts,
        "dimensions": settings.embed_dimensions,
        "encoding_format": "float",
    }
    resp = await client.post(url, json=req_body, headers=headers)
    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail=resp.text)

    data = resp.json()
    items = sorted(data.get("data", []), key=lambda item: int(item["index"]))
    if len(items) != len(texts):
        raise HTTPException(
            status_code=502,
            detail=f"Expected {len(texts)} embeddings, received {len(items)}.",
        )
    return [list(item["embedding"]) for item in items]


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

    def _get_client(request: Request) -> httpx.AsyncClient:
        return request.app.state.http_client

    @application.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "embed_model": cfg.openai_embed_model,
            "embed_dimensions": cfg.embed_dimensions,
            "anthropic_reasoning_effort": cfg.anthropic_reasoning_effort,
            "openai_configured": bool(cfg.openai_api_key),
            "anthropic_configured": bool(cfg.anthropic_api_key),
        }

    @application.post("/v1/embeddings")
    async def embeddings(request: Request) -> Response:
        if not cfg.openai_api_key:
            raise HTTPException(
                status_code=500,
                detail="OPENAI_API_KEY is not configured in model-gateway.",
            )

        payload = await request.json()
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Request body must be a JSON object.")

        forward_body = {
            k: v
            for k, v in payload.items()
            if k not in {"input_type", "truncate", "modality"}
        }
        forward_body["model"] = cfg.openai_embed_model
        forward_body["dimensions"] = cfg.embed_dimensions

        url = f"{cfg.openai_base_url.rstrip('/')}/embeddings"
        headers = {
            "Authorization": f"Bearer {cfg.openai_api_key}",
            "Content-Type": "application/json",
        }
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

        vectors = await _embed_with_openai(_get_client(request), cfg, [query, *documents])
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

        vectors = await _embed_with_openai(_get_client(request), cfg, [query_text, *documents])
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
        client = _get_client(request)

        if _is_claude_model(model):
            if not cfg.anthropic_api_key:
                raise HTTPException(
                    status_code=500,
                    detail="ANTHROPIC_API_KEY is not configured in model-gateway.",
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
            )
            resp = await client.post(url, json=anth_body, headers=headers)
            if resp.status_code >= 400:
                return Response(
                    content=resp.content,
                    status_code=resp.status_code,
                    media_type=resp.headers.get("content-type", "application/json"),
                )
            oai_resp = _anthropic_to_openai_response(resp.json(), requested_model=model)
            if payload.get("stream"):
                chunks = _openai_response_to_sse_bytes(oai_resp)

                async def iter_translated_sse():
                    for c in chunks:
                        yield c

                return StreamingResponse(
                    iter_translated_sse(),
                    status_code=200,
                    media_type="text/event-stream",
                )
            return JSONResponse(oai_resp)

        if not cfg.openai_api_key:
            raise HTTPException(
                status_code=500,
                detail="OPENAI_API_KEY is not configured in model-gateway.",
            )
        url = f"{cfg.openai_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {cfg.openai_api_key}",
            "Content-Type": "application/json",
        }
        forward_body = dict(payload)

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
