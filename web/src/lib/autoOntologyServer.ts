import crypto from "node:crypto";

interface CachedCookie {
  headerValue: string;
  baseUrl: string;
  expiresAtMs: number;
}

let cachedAuthCookie: CachedCookie | null = null;

export function getAutoOntologyUrl(): string {
  return (process.env.AUTO_ONTOLOGY_URL || process.env.APP_URL || "http://localhost:3000").replace(
    /\/+$/,
    "",
  );
}

export function hasConfiguredCredentials(): boolean {
  if (process.env.AUTO_ONTOLOGY_API_TOKEN?.trim()) {
    return true;
  }
  return Boolean(process.env.AUTO_ONTOLOGY_ADMIN_PASSWORD?.trim());
}

export async function getAuthHeaders(forceRefresh = false): Promise<Record<string, string>> {
  const apiToken = process.env.AUTO_ONTOLOGY_API_TOKEN?.trim();
  if (apiToken) {
    return { "x-api-key": apiToken };
  }

  const email = (process.env.AUTO_ONTOLOGY_ADMIN_EMAIL || "admin@chartspec.local").trim();
  const password = (process.env.AUTO_ONTOLOGY_ADMIN_PASSWORD || "").trim();
  if (!password) {
    return {};
  }

  const baseUrl = getAutoOntologyUrl();
  const now = Date.now();
  if (
    !forceRefresh &&
    cachedAuthCookie &&
    cachedAuthCookie.baseUrl === baseUrl &&
    cachedAuthCookie.expiresAtMs > now
  ) {
    return { cookie: cachedAuthCookie.headerValue };
  }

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
      const cookiePair = setCookie.split(";")[0];
      cachedAuthCookie = {
        headerValue: cookiePair,
        baseUrl,
        expiresAtMs: now + 4 * 60 * 1000,
      };
      return { cookie: cookiePair };
    }
  } catch {
    // Live Auto Ontology unreachable
  }
  return {};
}

export function ensureConversationId(input?: string): string {
  return input && input.trim() ? input : crypto.randomUUID();
}
