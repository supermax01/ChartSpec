import fs from "node:fs";
import path from "node:path";
import { NextResponse } from "next/server";
import demoPresets from "@/data/demoPresets.json";
import { getAuthHeaders, getAutoOntologyUrl } from "@/lib/autoOntologyServer";
import {
  CANONICAL_SQL_ATTRIBUTES,
  CANONICAL_TERMS,
} from "@/lib/sqlLineage";
import type {
  OntologyCatalog,
  OntologyCatalogAttribute,
  OntologyCatalogTerm,
} from "@/lib/types";

function readLatestOntologySha(): string {
  try {
    const receiptPath = path.resolve(process.cwd(), "..", "ontology", "provenance_receipt.json");
    if (fs.existsSync(receiptPath)) {
      const parsed = JSON.parse(fs.readFileSync(receiptPath, "utf-8")) as {
        artifacts?: Record<string, string>;
      };
      const firstSha = Object.values(parsed.artifacts ?? {})[0];
      if (firstSha) return firstSha;
    }
  } catch {
    // Standalone Docker container has no parent repo directory; fall back to bundled SHA
  }
  return String(demoPresets.ontology_sha256 || "verified-local-pack");
}

function extractItems(raw: unknown): Array<Record<string, unknown>> {
  if (Array.isArray(raw)) {
    return raw.filter((x): x is Record<string, unknown> => Boolean(x && typeof x === "object"));
  }
  if (raw && typeof raw === "object") {
    const obj = raw as Record<string, unknown>;
    const list = obj.terms ?? obj.items ?? obj.data ?? [];
    if (Array.isArray(list)) {
      return list.filter((x): x is Record<string, unknown> => Boolean(x && typeof x === "object"));
    }
  }
  return [];
}

export async function GET() {
  const baseUrl = getAutoOntologyUrl();
  const ontologySha = readLatestOntologySha();

  const termsByName = new Map<string, OntologyCatalogTerm>(
    CANONICAL_TERMS.map((t) => [t.name.toLowerCase(), { ...t }]),
  );
  const attrsByName = new Map<string, OntologyCatalogAttribute>(
    CANONICAL_SQL_ATTRIBUTES.map((a) => [a.name.toLowerCase(), { ...a }]),
  );

  let source: OntologyCatalog["source"] = "verified_local_pack";

  try {
    const headers = await getAuthHeaders();
    if (Object.keys(headers).length > 0) {
      const [termsRes, caRes] = await Promise.all([
        fetch(`${baseUrl}/api/terms`, {
          headers,
          signal: AbortSignal.timeout(2500),
        }),
        fetch(`${baseUrl}/api/custom-analyses`, {
          headers,
          signal: AbortSignal.timeout(2500),
        }),
      ]);

      if (termsRes.ok) {
        source = "live_auto_ontology";
        const liveTerms = extractItems(await termsRes.json());
        for (const lt of liveTerms) {
          const name = String(lt.name ?? "").trim();
          const desc = String(lt.description ?? "").trim();
          if (!name) continue;
          const existing = termsByName.get(name.toLowerCase());
          if (existing) {
            if (desc) existing.description = desc;
            if (typeof lt.description_certified === "boolean" || typeof lt.name_certified === "boolean") {
              existing.certified = Boolean(lt.description_certified ?? lt.name_certified ?? existing.certified);
            }
          }
        }
      }

      if (caRes.ok) {
        source = "live_auto_ontology";
        const liveCas = extractItems(await caRes.json());
        for (const ca of liveCas) {
          const name = String(ca.name ?? "").trim();
          const desc = String(ca.description ?? "").trim();
          const sql = String(ca.sql ?? "").trim();
          if (!name) continue;
          const key = name.toLowerCase();
          const existing = attrsByName.get(key);
          if (existing) {
            if (desc) existing.description = desc;
            if (sql) existing.sql = sql;
          } else {
            attrsByName.set(key, {
              name,
              term_name: "Certified Custom Analysis",
              table: "chartspec_clinical",
              grain: "certified expression",
              certified: true,
              description: desc || "Live Auto Ontology certified SQL analysis.",
              sql: sql || undefined,
            });
          }
        }
      }
    }
  } catch {
    // Fallback cleanly to verified local clinical pack catalog
  }

  const catalog: OntologyCatalog = {
    source,
    ontology_sha256: ontologySha,
    terms: Array.from(termsByName.values()),
    sql_attributes: Array.from(attrsByName.values()),
  };

  return NextResponse.json(catalog);
}
