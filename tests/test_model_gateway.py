"""Unit tests for ChartSpec local OpenAI + Claude model gateway."""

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
        "openai_base_url": "https://openai.mock/v1",
        "anthropic_base_url": "https://anthropic.mock/v1",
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
        "anthropic_configured": False,
    }


def test_health_rejects_placeholder_example_keys():
    transport = httpx.MockTransport(lambda req: httpx.Response(200))
    app = create_app(
        settings=_make_settings(
            openai_api_key="sk-proj-your-openai-key-here",
            anthropic_api_key="sk-ant-your-anthropic-key-here",
        ),
        http_client=httpx.AsyncClient(transport=transport),
    )
    with TestClient(app) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["openai_configured"] is False
    assert resp.json()["anthropic_configured"] is False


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
