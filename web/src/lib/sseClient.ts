import type { StepTrace } from "./types";

export interface StreamHandlers {
  onStep: (step: StepTrace) => void;
  onSql: (sql: string) => void;
  onResult: (payload: {
    response: string;
    sql_code: string;
    rows: Record<string, unknown>[];
    truncated?: boolean;
  }) => void;
  onError: (message: string) => void;
}

export async function streamAutoOntologyChat(
  question: string,
  conversationId: string,
  handlers: StreamHandlers,
): Promise<void> {
  const res = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, conversation_id: conversationId }),
  });

  if (!res.ok || !res.body) {
    const txt = await res.text().catch(() => "Request failed");
    throw new Error(txt || `HTTP ${res.status}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";

    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line.startsWith("data:")) continue;
      const payload = line.slice("data:".length).trim();
      if (payload === "[DONE]") return;

      try {
        const evt = JSON.parse(payload) as Record<string, unknown>;
        const kind = String(evt.type ?? "");
        if (kind === "step") {
          handlers.onStep({
            node: String(evt.node ?? "agent"),
            phase: String(evt.phase ?? ""),
            thought: evt.thought ? String(evt.thought) : undefined,
          });
        } else if (kind === "sql") {
          const sql = String(evt.sql ?? evt.sql_code ?? "");
          if (sql) handlers.onSql(sql);
        } else if (kind === "result") {
          const ans = (evt.answer ?? {}) as Record<string, unknown>;
          let rawRows: unknown = ans.sql_response_from_db ?? ans.result;
          if (
            Array.isArray(rawRows) &&
            rawRows.length === 1 &&
            typeof rawRows[0] === "string"
          ) {
            try {
              rawRows = JSON.parse(rawRows[0]);
            } catch {
              rawRows = [];
            }
          }
          const rows = Array.isArray(rawRows)
            ? (rawRows as Record<string, unknown>[])
            : rawRows && typeof rawRows === "object"
              ? [rawRows as Record<string, unknown>]
              : [];
          handlers.onResult({
            response: String(ans.response ?? ""),
            sql_code: String(ans.sql_code ?? ""),
            rows,
            truncated: Boolean(ans.truncated),
          });
        } else if (kind === "error") {
          handlers.onError(String(evt.message ?? "Unknown Auto Ontology error"));
        }
      } catch {
        // Ignore malformed partial SSE line
      }
    }
  }
}
