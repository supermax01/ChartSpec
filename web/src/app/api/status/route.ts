import { NextResponse } from "next/server";
import demoPresets from "@/data/demoPresets.json";
import { getAutoOntologyUrl } from "@/lib/autoOntologyServer";

export async function GET() {
  const autoOntologyUrl = getAutoOntologyUrl();
  let liveAvailable = false;

  try {
    const res = await fetch(`${autoOntologyUrl}/.well-known/oauth-authorization-server`, {
      signal: AbortSignal.timeout(1500),
    });
    liveAvailable = res.ok;
  } catch {
    liveAvailable = false;
  }

  return NextResponse.json({
    live_available: liveAvailable,
    auto_ontology_url: autoOntologyUrl,
    preset_count: demoPresets.presets.length,
  });
}
