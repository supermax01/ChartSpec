import { NextRequest } from "next/server";
import {
  ensureConversationId,
  getAuthHeaders,
  getAutoOntologyUrl,
} from "@/lib/autoOntologyServer";

export async function POST(request: NextRequest) {
  const body = (await request.json()) as { question?: string; conversation_id?: string };
  const question = String(body.question ?? "").trim();
  if (!question) {
    return new Response(JSON.stringify({ error: "question is required" }), {
      status: 400,
      headers: { "Content-Type": "application/json" },
    });
  }

  const baseUrl = getAutoOntologyUrl();
  const payload = JSON.stringify({
    question,
    conversation_id: ensureConversationId(body.conversation_id),
  });

  let headers = await getAuthHeaders();
  let upstream = await fetch(`${baseUrl}/api/chat/completions`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Origin: baseUrl,
      ...headers,
    },
    body: payload,
  });

  if (upstream.status === 401) {
    headers = await getAuthHeaders(true);
    upstream = await fetch(`${baseUrl}/api/chat/completions`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: baseUrl,
        ...headers,
      },
      body: payload,
    });
  }

  if (!upstream.ok || !upstream.body) {
    const detail = await upstream.text().catch(() => "Upstream error");
    return new Response(JSON.stringify({ error: detail }), {
      status: upstream.status || 502,
      headers: { "Content-Type": "application/json" },
    });
  }

  return new Response(upstream.body, {
    status: 200,
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache",
      Connection: "keep-alive",
    },
  });
}
