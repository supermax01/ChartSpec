import crypto from "node:crypto";

export function getAutoOntologyUrl(): string {
  return (process.env.AUTO_ONTOLOGY_URL || process.env.APP_URL || "http://localhost:3000").replace(
    /\/+$/,
    "",
  );
}

export async function getAuthHeaders(): Promise<Record<string, string>> {
  const apiToken = process.env.AUTO_ONTOLOGY_API_TOKEN;
  if (apiToken) {
    return { "x-api-key": apiToken };
  }

  const email = process.env.AUTO_ONTOLOGY_ADMIN_EMAIL || "admin@chartspec.local";
  const password = process.env.AUTO_ONTOLOGY_ADMIN_PASSWORD || "";
  if (!password) {
    return {};
  }

  const baseUrl = getAutoOntologyUrl();
  try {
    const res = await fetch(`${baseUrl}/api/auth/sign-in/email`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: baseUrl,
      },
      body: JSON.stringify({ email, password }),
      signal: AbortSignal.timeout(5000),
    });
    const setCookie = res.headers.get("set-cookie");
    if (res.ok && setCookie) {
      return { cookie: setCookie.split(";")[0] };
    }
  } catch {
    // Live Auto Ontology unreachable
  }
  return {};
}

export function ensureConversationId(input?: string): string {
  return input && input.trim() ? input : crypto.randomUUID();
}
