"""Unit tests for ChartSpec local OpenAI + Claude + optional Gemini model gateway."""

from __future__ import annotations

import json
import math

import httpx
from fastapi.testclient import TestClient

from services.model_gateway.app import Settings, create_app


def _make_settings(**overrides) -> Settings:
    defaults = {
        "openai_api_key": "sk-openai-test",
        "anthropic_api_key": "sk-ant-test",
        "gemini_api_key": "",
        "openai_base_url": "https://openai.mock/v1",
        "anthropic_base_url": "https://anthropic.mock/v1",
        "gemini_base_url": "https://gemini.mock/v1beta",
        "openai_embed_model": "text-embedding-3-large",
        "embed_dimensions": 2048,
        "anthropic_reasoning_effort": "medium",
        "anthropic_relax_tool_choice": True,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_health_reports_dimensions_and_providers():
    transport = httpx.MockTransport(lambda req: httpx.Response(200))
    app = create_app(
        settings=_make_settings(anthropic_api_key=""),
        http_client=httpx.AsyncClient(transport=transport),
    )
    with TestClient(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "embed_model": "text-embedding-3-large",
        "embed_dimensions": 2048,
        "anthropic_reasoning_effort": "medium",
        "openai_configured": True,
        "openai_chat_configured": True,
        "openai_embed_configured": True,
        "chat_base_url": "https://openai.mock/v1",
        "embed_base_url": "https://openai.mock/v1",
        "embed_cache_hits": 0,
        "embed_cache_misses": 0,
        "embed_cache_size": 0,
        "anthropic_configured": False,
        "gemini_configured": False,
    }


def test_health_rejects_placeholder_example_keys():
    transport = httpx.MockTransport(lambda req: httpx.Response(200))
    app = create_app(
        settings=_make_settings(
            openai_api_key="sk-proj-your-openai-key-here",
            anthropic_api_key="sk-ant-your-anthropic-key-here",
            gemini_api_key="your-gemini-key-here",
        ),
        http_client=httpx.AsyncClient(transport=transport),
    )
    with TestClient(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["openai_configured"] is False
    assert resp.json()["anthropic_configured"] is False
    assert resp.json()["gemini_configured"] is False


def test_embeddings_strips_nvidia_fields_and_injects_2048_dims():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [{"object": "embedding", "index": 0, "embedding": [0.1] * 2048}],
                "model": "text-embedding-3-large",
            },
        )

    app = create_app(
        settings=_make_settings(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with TestClient(app) as client:
        resp = client.post(
            "/v1/embeddings",
            json={
                "model": "ignored-upstream-model",
                "input": ["Sepsis-3 ICU stay"],
                "encoding_format": "float",
                "input_type": "query",
                "truncate": "END",
                "modality": "text",
            },
        )

    assert resp.status_code == 200
    assert captured["url"] == "https://openai.mock/v1/embeddings"
    assert captured["auth"] == "Bearer sk-openai-test"
    assert captured["body"]["model"] == "text-embedding-3-large"
    assert captured["body"]["dimensions"] == 2048
    for nvidia_key in ("input_type", "truncate", "modality"):
        assert nvidia_key not in captured["body"]
    assert len(resp.json()["data"][0]["embedding"]) == 2048


def test_rerank_v1_computes_cosine_order_and_respects_top_n():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        assert body["dimensions"] == 2048
        assert body["input"] == ["vasopressor dose", "unrelated note", "norepinephrine rate"]
        vecs = [
            [1.0, 0.0],
            [0.0, 1.0],
            [1.0, 1.0],
        ]
        return httpx.Response(
            200,
            json={"data": [{"index": i, "embedding": vec} for i, vec in enumerate(vecs)]},
        )

    app = create_app(
        settings=_make_settings(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with TestClient(app) as client:
        resp = client.post(
            "/v1/rerank",
            json={
                "model": "cosine-embed-2048",
                "query": "vasopressor dose",
                "documents": ["unrelated note", "norepinephrine rate"],
                "top_n": 1,
            },
        )

    assert resp.status_code == 200
    results = resp.json()["results"]
    assert len(results) == 1
    assert results[0]["index"] == 1
    assert math.isclose(results[0]["relevance_score"], 1.0 / math.sqrt(2.0), rel_tol=1e-6)


def test_reranking_nim_contract_returns_sorted_logits():
    def handler(request: httpx.Request) -> httpx.Response:
        vecs = [
            [1.0, 0.0],
            [0.2, 0.8],
            [0.9, 0.1],
        ]
        return httpx.Response(
            200,
            json={"data": [{"index": i, "embedding": vec} for i, vec in enumerate(vecs)]},
        )

    app = create_app(
        settings=_make_settings(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with TestClient(app) as client:
        resp = client.post(
            "/v1/reranking",
            json={
                "model": "cosine-embed-2048",
                "query": {"text": "fluid balance"},
                "passages": [{"text": "bed count"}, {"text": "net intake output"}],
                "truncate": "END",
            },
        )

    assert resp.status_code == 200
    rankings = resp.json()["rankings"]
    assert [r["index"] for r in rankings] == [1, 0]
    assert rankings[0]["logit"] > rankings[1]["logit"]


def test_rerank_empty_documents_skips_upstream():
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(500)

    app = create_app(
        settings=_make_settings(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with TestClient(app) as client:
        r1 = client.post("/v1/rerank", json={"query": "q", "documents": []})
        r2 = client.post("/v1/reranking", json={"query": {"text": "q"}, "passages": []})

    assert not called
    assert r1.json() == {"results": []}
    assert r2.json() == {"rankings": []}


def test_chat_completions_routes_openai_verbatim():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-1",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "SELECT 1;"}}],
            },
        )

    app = create_app(
        settings=_make_settings(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with TestClient(app) as client:
        resp = client.post(
            "/v1/chat/completions",
            json={
                "model": "gpt-4.1",
                "messages": [{"role": "user", "content": "hi"}],
                "temperature": 0.2,
                "top_p": 0.9,
            },
        )

    assert resp.status_code == 200
    assert captured["url"] == "https://openai.mock/v1/chat/completions"
    assert captured["auth"] == "Bearer sk-openai-test"
    assert captured["body"]["top_p"] == 0.9


def test_chat_completions_translates_claude_sonnet_55_with_medium_effort_and_tools():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["x_api_key"] = request.headers.get("x-api-key")
        captured["version"] = request.headers.get("anthropic-version")
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={
                "id": "msg_123",
                "type": "message",
                "role": "assistant",
                "stop_reason": "tool_use",
                "content": [
                    {"type": "thinking", "thinking": "Internal reasoning"},
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "retrieve",
                        "input": {"q": "icu"},
                    },
                ],
                "usage": {
                    "input_tokens": 120,
                    "cache_creation_input_tokens": 30,
                    "cache_read_input_tokens": 500,
                    "output_tokens": 45,
                },
            },
        )

    app = create_app(
        settings=_make_settings(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with TestClient(app) as client:
        resp = client.post(
            "/v1/chat/completions",
            json={
                "model": "aws/anthropic/claude-sonnet-5-5",
                "messages": [
                    {"role": "system", "content": "You write clinical SQL."},
                    {"role": "user", "content": "Part 1"},
                    {"role": "user", "content": "Part 2"},
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_0",
                                "type": "function",
                                "function": {"name": "retrieve", "arguments": '{"q": "stay"}'},
                            }
                        ],
                    },
                    {"role": "tool", "tool_call_id": "call_0", "content": "icustays found"},
                ],
                "temperature": 0.0,
                "top_p": 0.95,
                "response_format": {"type": "json_object"},
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "retrieve",
                            "description": "Search ontology",
                            "parameters": {
                                "type": "object",
                                "properties": {"q": {"type": "string"}},
                            },
                        },
                    }
                ],
                "tool_choice": {"type": "function", "function": {"name": "retrieve"}},
            },
        )

    assert resp.status_code == 200
    assert captured["url"] == "https://anthropic.mock/v1/messages"
    assert captured["x_api_key"] == "sk-ant-test"
    assert captured["version"] == "2023-06-01"

    body = captured["body"]
    assert body["model"] == "claude-sonnet-5-5"
    assert body["output_config"] == {"effort": "medium"}
    assert "temperature" not in body
    assert "top_p" not in body
    assert isinstance(body["system"], list)
    assert "Respond with valid JSON only." in body["system"][0]["text"]
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "tool_choice" not in body
    assert body["tools"][0]["input_schema"]["properties"]["q"]["type"] == "string"
    assert body["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    # Consecutive user messages merged cleanly + penultimate message cached
    assert [m["role"] for m in body["messages"]] == ["user", "assistant", "user"]
    assert len(body["messages"][0]["content"]) == 2
    assert body["messages"][1]["content"][0]["type"] == "tool_use"
    assert body["messages"][1]["content"][-1]["cache_control"] == {"type": "ephemeral"}
    assert body["messages"][2]["content"][0]["type"] == "tool_result"

    data = resp.json()
    assert data["choices"][0]["finish_reason"] == "tool_calls"
    assert data["choices"][0]["message"]["content"] is None
    assert data["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "retrieve"
    assert data["usage"]["prompt_tokens"] == 650
    assert data["usage"]["total_tokens"] == 695
    assert data["usage"]["prompt_tokens_details"]["cached_tokens"] == 500


def test_chat_completions_claude_streaming_emits_openai_sse_chunks():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "msg_stream",
                "stop_reason": "end_turn",
                "content": [
                    {"type": "thinking", "thinking": "Thinking..."},
                    {"type": "text", "text": "SELECT 1;"},
                ],
                "usage": {"input_tokens": 10, "output_tokens": 5},
            },
        )

    app = create_app(
        settings=_make_settings(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with TestClient(app) as client:
        with client.stream(
            "POST",
            "/v1/chat/completions",
            json={
                "model": "aws/anthropic/claude-sonnet-5-5",
                "messages": [{"role": "user", "content": "hi"}],
                "stream": True,
            },
        ) as resp:
            body = b"".join(resp.iter_bytes())

    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers["content-type"]
    assert b"SELECT 1;" in body
    assert b"Thinking..." not in body
    assert b"data: [DONE]" in body


def test_chat_completions_claude_true_incremental_sse_stream_and_tool_deltas():
    sse_events = [
        {
            "type": "message_start",
            "message": {
                "id": "msg_live_sse",
                "usage": {
                    "input_tokens": 20,
                    "cache_creation_input_tokens": 0,
                    "cache_read_input_tokens": 400,
                    "output_tokens": 1,
                },
            },
        },
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}},
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "thinking_delta", "thinking": "Secret reasoning"},
        },
        {"type": "content_block_stop", "index": 0},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "text_delta", "text": "SELECT "},
        },
        {
            "type": "content_block_delta",
            "index": 1,
            "delta": {"type": "text_delta", "text": "COUNT(*);"},
        },
        {"type": "content_block_stop", "index": 1},
        {
            "type": "content_block_start",
            "index": 2,
            "content_block": {"type": "tool_use", "id": "toolu_99", "name": "run_sql", "input": {}},
        },
        {
            "type": "content_block_delta",
            "index": 2,
            "delta": {"type": "input_json_delta", "partial_json": '{"sql":'},
        },
        {
            "type": "content_block_delta",
            "index": 2,
            "delta": {"type": "input_json_delta", "partial_json": '"SELECT 1"}'},
        },
        {"type": "content_block_stop", "index": 2},
        {
            "type": "message_delta",
            "delta": {"stop_reason": "tool_use"},
            "usage": {"output_tokens": 18},
        },
        {"type": "message_stop"},
    ]
    sse_payload = "".join(
        f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in sse_events
    ).encode("utf-8")

    captured_req: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_req["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            content=sse_payload,
            headers={"content-type": "text/event-stream; charset=utf-8"},
        )

    app = create_app(
        settings=_make_settings(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    chunks: list[dict] = []
    with TestClient(app) as client:
        with client.stream(
            "POST",
            "/v1/chat/completions",
            json={
                "model": "aws/anthropic/claude-sonnet-5-5",
                "messages": [{"role": "user", "content": "count rows"}],
                "stream": True,
                "stream_options": {"include_usage": True},
            },
        ) as resp:
            raw_text = b"".join(resp.iter_bytes()).decode("utf-8")

    assert captured_req["body"]["stream"] is True
    assert "Secret reasoning" not in raw_text
    for line in raw_text.splitlines():
        if line.startswith("data:") and line.strip() != "data: [DONE]":
            chunks.append(json.loads(line[len("data:") :].strip()))

    assert len(chunks) >= 5
    text_pieces = [
        c["choices"][0]["delta"].get("content", "")
        for c in chunks
        if c["choices"][0]["delta"].get("content")
    ]
    assert "".join(text_pieces) == "SELECT COUNT(*);"
    tool_deltas = [
        c["choices"][0]["delta"]["tool_calls"][0]
        for c in chunks
        if c["choices"][0]["delta"].get("tool_calls")
    ]
    # OpenAI tool_calls index starts at 0 even though Anthropic block index was 2
    assert all(td["index"] == 0 for td in tool_deltas)
    assert tool_deltas[0]["id"] == "toolu_99"
    assert tool_deltas[0]["function"]["name"] == "run_sql"
    joined_args = "".join(td["function"].get("arguments", "") for td in tool_deltas)
    assert joined_args == '{"sql":"SELECT 1"}'
    assert chunks[-1]["choices"][0]["finish_reason"] == "tool_calls"
    assert chunks[-1]["usage"]["prompt_tokens"] == 420
    assert chunks[-1]["usage"]["prompt_tokens_details"]["cached_tokens"] == 400


def test_embedding_lru_cache_deduplicates_across_embeddings_and_reranking():
    upstream_inputs: list[list[str]] = []
    vec_map = {
        "doc_a": [1.0, 0.0],
        "doc_b": [0.0, 1.0],
        "query_1": [0.9, 0.1],
        "query_2": [0.1, 0.9],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        inp = body["input"]
        upstream_inputs.append(list(inp))
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": idx, "embedding": vec_map[text]}
                    for idx, text in enumerate(inp)
                ]
            },
        )

    app = create_app(
        settings=_make_settings(embed_dimensions=2),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with TestClient(app) as client:
        # 1) Pre-warm doc_a and doc_b via /v1/embeddings
        e_resp = client.post("/v1/embeddings", json={"input": ["doc_a", "doc_b"]})
        assert e_resp.status_code == 200
        assert len(upstream_inputs) == 1
        assert upstream_inputs[0] == ["doc_a", "doc_b"]

        # 2) Rerank query_1 against [doc_a, doc_b] -> ONLY query_1 should hit upstream!
        r1 = client.post(
            "/v1/ranking",
            json={"query": {"text": "query_1"}, "passages": [{"text": "doc_a"}, {"text": "doc_b"}]},
        )
        assert r1.status_code == 200
        assert [x["index"] for x in r1.json()["rankings"]] == [0, 1]
        assert len(upstream_inputs) == 2
        assert upstream_inputs[1] == ["query_1"]

        # 3) Repeat exact same rerank -> ZERO upstream calls!
        r2 = client.post(
            "/v1/ranking",
            json={"query": {"text": "query_1"}, "passages": [{"text": "doc_a"}, {"text": "doc_b"}]},
        )
        assert r2.status_code == 200
        assert len(upstream_inputs) == 2


def test_gemini_missing_key_fails_fast_with_clear_500():
    transport = httpx.MockTransport(lambda req: httpx.Response(200))
    app = create_app(
        settings=_make_settings(gemini_api_key="your-gemini-key-here"),
        http_client=httpx.AsyncClient(transport=transport),
    )
    with TestClient(app) as client:
        resp = client.post(
            "/v1/chat/completions",
            json={
                "model": "gemini-2.5-pro",
                "messages": [{"role": "user", "content": "SELECT 1;"}],
            },
        )
    assert resp.status_code == 500
    assert "GEMINI_API_KEY" in resp.json()["detail"]


def test_chat_completions_translates_gemini_with_tools_and_tool_results():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["x_goog_api_key"] = request.headers.get("x-goog-api-key")
        captured["body"] = json.loads(request.content.decode())
        return httpx.Response(
            200,
            json={
                "responseId": "gem_resp_42",
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [
                                {"text": "Internal Gemini thought", "thought": True},
                                {
                                    "functionCall": {
                                        "id": "gcall_1",
                                        "name": "retrieve",
                                        "args": {"q": "sepsis3 sofa"},
                                    }
                                },
                            ],
                        },
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 310,
                    "candidatesTokenCount": 25,
                    "totalTokenCount": 335,
                    "cachedContentTokenCount": 180,
                },
            },
        )

    app = create_app(
        settings=_make_settings(gemini_api_key="AIzaSyMockTestKey123"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with TestClient(app) as client:
        health_resp = client.get("/health")
        assert health_resp.json()["gemini_configured"] is True

        resp = client.post(
            "/v1/chat/completions",
            json={
                "model": "google/gemini-2.5-pro",
                "messages": [
                    {"role": "system", "content": "You write certified ICU SQL."},
                    {"role": "user", "content": "Find Sepsis-3"},
                    {"role": "user", "content": "cohort count"},
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_init",
                                "type": "function",
                                "function": {
                                    "name": "retrieve",
                                    "arguments": '{"q": "icustays"}',
                                },
                            }
                        ],
                    },
                    {
                        "role": "tool",
                        "tool_call_id": "call_init",
                        "content": '{"matches": ["mimiciv_icu.icustays"]}',
                    },
                ],
                "temperature": 0.1,
                "top_p": 0.9,
                "max_tokens": 2048,
                "response_format": {"type": "json_object"},
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "retrieve",
                            "description": "Search certified clinical ontology",
                            "parameters": {
                                "$schema": "http://json-schema.org/draft-07/schema#",
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {"q": {"type": "string", "title": "Query"}},
                                "required": ["q"],
                            },
                        },
                    }
                ],
                "tool_choice": {"type": "function", "function": {"name": "retrieve"}},
            },
        )

    assert resp.status_code == 200
    assert captured["url"] == "https://gemini.mock/v1beta/models/gemini-2.5-pro:generateContent"
    assert captured["x_goog_api_key"] == "AIzaSyMockTestKey123"

    gbody = captured["body"]
    assert "Respond with valid JSON only." in gbody["systemInstruction"]["parts"][0]["text"]
    assert gbody["generationConfig"]["responseMimeType"] == "application/json"
    assert gbody["generationConfig"]["maxOutputTokens"] == 2048
    assert [c["role"] for c in gbody["contents"]] == ["user", "model", "user"]
    assert len(gbody["contents"][0]["parts"]) == 2
    assert gbody["contents"][1]["parts"][0]["functionCall"]["name"] == "retrieve"
    assert gbody["contents"][2]["parts"][0]["functionResponse"]["name"] == "retrieve"

    decl = gbody["tools"][0]["functionDeclarations"][0]
    assert "$schema" not in decl["parameters"]
    assert "additionalProperties" not in decl["parameters"]
    assert "title" not in decl["parameters"]["properties"]["q"]
    assert gbody["toolConfig"] == {
        "functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": ["retrieve"]}
    }

    data = resp.json()
    assert data["id"] == "gem_resp_42"
    assert data["model"] == "google/gemini-2.5-pro"
    assert data["choices"][0]["finish_reason"] == "tool_calls"
    assert data["choices"][0]["message"]["content"] is None
    assert data["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "retrieve"
    assert json.loads(data["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]) == {
        "q": "sepsis3 sofa"
    }
    assert data["usage"]["prompt_tokens"] == 310
    assert data["usage"]["completion_tokens"] == 25
    assert data["usage"]["total_tokens"] == 335
    assert data["usage"]["prompt_tokens_details"]["cached_tokens"] == 180


def test_chat_completions_gemini_true_incremental_sse_stream_and_tool_calls():
    gem_events = [
        {
            "responseId": "gem_stream_1",
            "candidates": [
                {
                    "content": {
                        "role": "model",
                        "parts": [{"text": "Hidden reasoning", "thought": True}],
                    }
                }
            ],
        },
        {
            "responseId": "gem_stream_1",
            "candidates": [
                {
                    "content": {
                        "role": "model",
                        "parts": [{"text": "SELECT "}],
                    }
                }
            ],
        },
        {
            "responseId": "gem_stream_1",
            "candidates": [
                {
                    "content": {
                        "role": "model",
                        "parts": [
                            {"text": "COUNT(*);"},
                            {
                                "functionCall": {
                                    "id": "gcall_99",
                                    "name": "run_sql",
                                    "args": {"sql": "SELECT 1"},
                                }
                            },
                        ],
                    },
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 150,
                "candidatesTokenCount": 12,
                "totalTokenCount": 162,
                "cachedContentTokenCount": 100,
            },
        },
    ]
    sse_bytes = "".join(f"data: {json.dumps(e)}\n\n" for e in gem_events).encode("utf-8")
    captured_url: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_url["url"] = str(request.url)
        return httpx.Response(
            200,
            content=sse_bytes,
            headers={"content-type": "text/event-stream; charset=utf-8"},
        )

    app = create_app(
        settings=_make_settings(gemini_api_key="AIzaSyMockStreamKey"),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    chunks: list[dict] = []
    with TestClient(app) as client:
        with client.stream(
            "POST",
            "/v1/chat/completions",
            json={
                "model": "gemini-2.5-flash",
                "messages": [{"role": "user", "content": "count rows"}],
                "stream": True,
                "stream_options": {"include_usage": True},
            },
        ) as resp:
            raw_text = b"".join(resp.iter_bytes()).decode("utf-8")

    assert (
        captured_url["url"]
        == "https://gemini.mock/v1beta/models/gemini-2.5-flash:streamGenerateContent?alt=sse"
    )
    assert "Hidden reasoning" not in raw_text
    for line in raw_text.splitlines():
        if line.startswith("data:") and line.strip() != "data: [DONE]":
            chunks.append(json.loads(line[len("data:") :].strip()))

    text_pieces = [
        c["choices"][0]["delta"].get("content", "")
        for c in chunks
        if c["choices"][0]["delta"].get("content")
    ]
    assert "".join(text_pieces) == "SELECT COUNT(*);"
    tool_deltas = [
        c["choices"][0]["delta"]["tool_calls"][0]
        for c in chunks
        if c["choices"][0]["delta"].get("tool_calls")
    ]
    assert len(tool_deltas) == 1
    assert tool_deltas[0]["id"] == "gcall_99"
    assert tool_deltas[0]["function"]["name"] == "run_sql"
    assert json.loads(tool_deltas[0]["function"]["arguments"]) == {"sql": "SELECT 1"}
    assert chunks[-1]["choices"][0]["finish_reason"] == "tool_calls"
    assert chunks[-1]["usage"]["prompt_tokens"] == 150
    assert chunks[-1]["usage"]["prompt_tokens_details"]["cached_tokens"] == 100


def test_split_chat_and_embed_routing_with_fallback():
    captured_requests: list[tuple[str, str | None, dict]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        captured_requests.append((str(request.url), request.headers.get("authorization"), body))
        if str(request.url).endswith("/embeddings"):
            return httpx.Response(
                200,
                json={"data": [{"index": 0, "embedding": [0.25, 0.75]}]},
            )
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-split",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "OK"}}],
            },
        )

    app = create_app(
        settings=_make_settings(
            openai_api_key="sk-fallback-key",
            openai_base_url="https://fallback.mock/v1",
            openai_chat_base_url="https://openrouter.mock/api/v1",
            openai_chat_api_key="sk-or-chat-key",
            openai_embed_base_url="",
            openai_embed_api_key="",
            embed_dimensions=2,
            gateway_fast_model="llama-3.3-70b-versatile",
        ),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with TestClient(app) as client:
        health = client.get("/health").json()
        assert health["openai_chat_configured"] is True
        assert health["openai_embed_configured"] is True
        assert health["chat_base_url"] == "https://openrouter.mock/api/v1"
        assert health["embed_base_url"] == "https://fallback.mock/v1"

        chat_resp = client.post(
            "/v1/chat/completions",
            json={"model": "fast", "messages": [{"role": "user", "content": "hi"}]},
        )
        embed_resp = client.post("/v1/embeddings", json={"input": "sepsis"})

    assert chat_resp.status_code == 200
    assert embed_resp.status_code == 200
    assert captured_requests[0][0] == "https://openrouter.mock/api/v1/chat/completions"
    assert captured_requests[0][1] == "Bearer sk-or-chat-key"
    assert captured_requests[0][2]["model"] == "llama-3.3-70b-versatile"
    assert captured_requests[1][0] == "https://fallback.mock/v1/embeddings"
    assert captured_requests[1][1] == "Bearer sk-fallback-key"


def test_keyless_local_openai_hosts_omit_auth_header_and_respect_flag():
    for host in ("localhost", "127.0.0.1", "[::1]", "host.docker.internal", "ollama", "vllm"):
        captured_headers: list[dict[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured_headers.append(dict(request.headers))
            if str(request.url).endswith("/embeddings"):
                return httpx.Response(
                    200,
                    json={"data": [{"index": 0, "embedding": [0.5, 0.5]}]},
                )
            return httpx.Response(
                200,
                json={"choices": [{"index": 0, "message": {"role": "assistant", "content": "hi"}}]},
            )

        app = create_app(
            settings=_make_settings(
                openai_api_key="sk-proj-your-openai-key-here",
                openai_chat_base_url=f"http://{host}:11434/v1",
                openai_chat_api_key="",
                openai_embed_base_url=f"http://{host}:11434/v1",
                openai_embed_api_key="",
                allow_keyless_local_openai=True,
                embed_dimensions=2,
            ),
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
        with TestClient(app) as client:
            health = client.get("/health").json()
            assert health["openai_configured"] is True
            assert health["openai_chat_configured"] is True
            assert health["openai_embed_configured"] is True

            c_resp = client.post(
                "/v1/chat/completions",
                json={"model": "qwen2.5:32b", "messages": [{"role": "user", "content": "hi"}]},
            )
            e_resp = client.post("/v1/embeddings", json={"input": "lactate"})

        assert c_resp.status_code == 200
        assert e_resp.status_code == 200
        assert len(captured_headers) == 2
        assert all("authorization" not in h for h in captured_headers)

    # Disabling allow_keyless_local_openai blocks keyless localhost; remote always fails
    noop_transport = httpx.MockTransport(lambda req: httpx.Response(200))
    strict_local_app = create_app(
        settings=_make_settings(
            openai_api_key="",
            openai_base_url="http://localhost:11434/v1",
            allow_keyless_local_openai=False,
        ),
        http_client=httpx.AsyncClient(transport=noop_transport),
    )
    remote_keyless_app = create_app(
        settings=_make_settings(
            openai_api_key="",
            openai_base_url="https://api.groq.com/openai/v1",
            allow_keyless_local_openai=True,
        ),
        http_client=httpx.AsyncClient(transport=noop_transport),
    )
    with TestClient(strict_local_app) as c1, TestClient(remote_keyless_app) as c2:
        assert c1.get("/health").json()["openai_configured"] is False
        assert c1.post(
            "/v1/chat/completions",
            json={"model": "llama3", "messages": [{"role": "user", "content": "hi"}]},
        ).status_code == 500
        assert c2.get("/health").json()["openai_configured"] is False
        assert c2.post(
            "/v1/embeddings",
            json={"input": "sofa"},
        ).status_code == 500


def test_embedding_cache_persists_to_jsonl_and_reloads_on_startup(tmp_path):
    cache_file = tmp_path / "nested" / "embed_cache.jsonl"
    upstream_calls: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        inp = json.loads(request.content.decode())["input"]
        upstream_calls.append(list(inp))
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": i, "embedding": [float(i + 1), 0.5]}
                    for i in range(len(inp))
                ]
            },
        )

    app_1 = create_app(
        settings=_make_settings(embed_dimensions=2, embed_cache_path=str(cache_file)),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with TestClient(app_1) as client_1:
        r1 = client_1.post("/v1/embeddings", json={"input": ["sepsis", "lactate"]})
        assert r1.status_code == 200
        h1 = client_1.get("/health").json()
        assert h1["embed_cache_misses"] == 2
        assert h1["embed_cache_hits"] == 0
        assert h1["embed_cache_size"] == 2

    assert cache_file.exists()
    lines = cache_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2

    # Simulate partial corrupt line at end of file; startup must ignore safely
    with cache_file.open("a", encoding="utf-8") as fh:
        fh.write("{corrupt-json\n")

    app_2 = create_app(
        settings=_make_settings(embed_dimensions=2, embed_cache_path=str(cache_file)),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with TestClient(app_2) as client_2:
        h2_before = client_2.get("/health").json()
        assert h2_before["embed_cache_size"] == 2
        assert h2_before["embed_cache_hits"] == 0
        assert h2_before["embed_cache_misses"] == 0

        r2 = client_2.post("/v1/embeddings", json={"input": ["sepsis", "lactate"]})
        assert r2.status_code == 200
        assert r2.json()["data"][0]["embedding"] == [1.0, 0.5]
        assert r2.json()["data"][1]["embedding"] == [2.0, 0.5]

        h2_after = client_2.get("/health").json()
        assert h2_after["embed_cache_hits"] == 2
        assert h2_after["embed_cache_misses"] == 0
        assert len(upstream_calls) == 1
