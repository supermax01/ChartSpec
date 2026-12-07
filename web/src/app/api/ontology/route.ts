import { NextResponse } from "next/server";
import demoPresets from "@/data/demoPresets.json";
import { getAuthHeaders, getAutoOntologyUrl } from "@/lib/autoOntologyServer";

export async function GET() {
  const baseUrl = getAutoOntologyUrl();
  const headers = await getAuthHeaders();

  try {
    const [termsRes, graphRes] = await Promise.all([
      fetch(`${baseUrl}/api/terms`, {
        headers,
        signal: AbortSignal.timeout(2500),
      }),
      fetch(`${baseUrl}/api/exploration/graph`, {
        headers,
        signal: AbortSignal.timeout(2500),
      }),
    ]);

    if (termsRes.ok && graphRes.ok) {
      return NextResponse.json({
        source: "live_auto_ontology",
        terms: await termsRes.json(),
        semantic_graph: await graphRes.json(),
      });
    }
  } catch {
    // Fallback to verified offline preset provenance
  }

  return NextResponse.json({
    source: "verified_local_pack",
    ontology_sha256: demoPresets.ontology_sha256,
    presets: demoPresets.presets.map((p) => ({
      id: p.id,
      definitions_used: p.definitions_used,
      join_graph: p.join_graph,
    })),
  });
}
