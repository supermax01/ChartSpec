import { NextResponse } from "next/server";
import demoPresets from "@/data/demoPresets.json";
import { getAuthHeaders, getAutoOntologyUrl } from "@/lib/autoOntologyServer";

export async function GET() {
  const autoOntologyUrl = getAutoOntologyUrl();
  let serverReachable = false;
  let authReady = false;

  try {
    const res = await fetch(`${autoOntologyUrl}/.well-known/oauth-authorization-server`, {
      signal: AbortSignal.timeout(1500),
    });
    serverReachable = res.ok;
    if (serverReachable) {
      const headers = await getAuthHeaders();
      authReady = Object.keys(headers).length > 0;
    }
  } catch {
    serverReachable = false;
    authReady = false;
  }

  return NextResponse.json({
    live_available: serverReachable && authReady,
    server_reachable: serverReachable,
    auth_ready: authReady,
    auto_ontology_url: autoOntologyUrl,
    preset_count: demoPresets.presets.length,
  });
}
