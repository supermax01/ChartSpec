import fs from "node:fs";
import path from "node:path";
import { NextResponse } from "next/server";
import demoPresets from "@/data/demoPresets.json";
import { getAuthHeaders, getAutoOntologyUrl } from "@/lib/autoOntologyServer";
import {
  CANONICAL_GOVERNANCE_STATUS,
  CANONICAL_SEMANTIC_ZONES,
  CANONICAL_SQL_ATTRIBUTES,
  CANONICAL_TERMS,
} from "@/lib/sqlLineage";
import type {
  GovernanceStatus,
  OntologyCatalog,
  OntologyCatalogAttribute,
  OntologyCatalogTerm,
  SemanticZoneInfo,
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

function resolveAdminUidFromOwners(raw: unknown): string | null {
  const owners = extractItems(raw);
  let fallbackUid: string | null = null;
  for (const owner of owners) {
    if (owner.kind !== "user" || typeof owner.id !== "string" || !owner.id.trim()) continue;
    if (!fallbackUid) fallbackUid = owner.id.trim();
    const perms = Array.isArray(owner.permissions)
      ? owner.permissions.map((p) => String(p))
      : [];
    if (perms.includes("zone:manage") || perms.includes("tag:manage")) {
      return owner.id.trim();
    }
  }
  return fallbackUid;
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
  let governance: GovernanceStatus = {
    ...CANONICAL_GOVERNANCE_STATUS,
    zones: CANONICAL_SEMANTIC_ZONES.map((z) => ({ ...z })),
    tags: [...CANONICAL_GOVERNANCE_STATUS.tags],
    pii_columns_withheld: [...CANONICAL_GOVERNANCE_STATUS.pii_columns_withheld],
  };

  try {
    const headers = await getAuthHeaders();
    if (Object.keys(headers).length > 0) {
      const [termsRes, caRes, ownersRes, tagsRes, rulesRes] = await Promise.all([
        fetch(`${baseUrl}/api/terms`, {
          headers,
          signal: AbortSignal.timeout(2500),
        }),
        fetch(`${baseUrl}/api/custom-analyses`, {
          headers,
          signal: AbortSignal.timeout(2500),
        }),
        fetch(`${baseUrl}/api/owners`, {
          headers,
          signal: AbortSignal.timeout(2500),
        }).catch(() => null),
        fetch(`${baseUrl}/api/tags`, {
          headers,
          signal: AbortSignal.timeout(2500),
        }).catch(() => null),
        fetch(`${baseUrl}/api/rules`, {
          headers,
          signal: AbortSignal.timeout(2500),
        }).catch(() => null),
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
            if (
              typeof lt.description_certified === "boolean" ||
              typeof lt.name_certified === "boolean"
            ) {
              existing.certified = Boolean(
                lt.description_certified ?? lt.name_certified ?? existing.certified,
              );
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

      // Live Semantic Zones, Tags & PII Auto-Tagging Rules
      const zonesByName = new Map<string, SemanticZoneInfo>(
        CANONICAL_SEMANTIC_ZONES.map((z) => [z.name.toLowerCase(), { ...z }]),
      );
      let liveGovFetched = false;

      if (ownersRes && ownersRes.ok) {
        const adminUid = resolveAdminUidFromOwners(await ownersRes.json());
        if (adminUid) {
          const zonesRes = await fetch(
            `${baseUrl}/api/zones?uid=${encodeURIComponent(adminUid)}`,
            {
              headers,
              signal: AbortSignal.timeout(2500),
            },
          ).catch(() => null);

          if (zonesRes && zonesRes.ok) {
            liveGovFetched = true;
            const liveZones = extractItems(await zonesRes.json());
            for (const lz of liveZones) {
              const name = String(lz.name ?? "").trim();
              if (!name) continue;
              const key = name.toLowerCase();
              const color = String(lz.color ?? "#0ea5e9").trim();
              const enabled = typeof lz.enabled === "boolean" ? lz.enabled : true;
              const id = typeof lz.id === "string" ? lz.id : undefined;
              const existing = zonesByName.get(key);
              if (existing) {
                existing.id = id;
                existing.color = color || existing.color;
                existing.enabled = enabled;
              } else {
                zonesByName.set(key, {
                  id,
                  name,
                  color,
                  enabled,
                  schemas: [],
                  tables: [],
                });
              }
            }
          }
        }
      }

      let liveTagNames = governance.tags;
      if (tagsRes && tagsRes.ok) {
        liveGovFetched = true;
        const parsedTags = extractItems(await tagsRes.json())
          .map((t) => String(t.name ?? "").trim())
          .filter(Boolean);
        if (parsedTags.length > 0) {
          liveTagNames = parsedTags;
        }
      }

      let piiRulesCount = governance.pii_rules_active;
      if (rulesRes && rulesRes.ok) {
        liveGovFetched = true;
        const parsedRules = extractItems(await rulesRes.json());
        if (parsedRules.length > 0) {
          piiRulesCount = parsedRules.length;
        }
      }

      if (liveGovFetched) {
        governance = {
          ...governance,
          source: "live_auto_ontology",
          zones: Array.from(zonesByName.values()),
          tags: liveTagNames,
          pii_rules_active: piiRulesCount,
        };
      }
    }
  } catch {
    // Fallback cleanly to verified local clinical pack & governance spec
  }

  const catalog: OntologyCatalog = {
    source,
    ontology_sha256: ontologySha,
    terms: Array.from(termsByName.values()),
    sql_attributes: Array.from(attrsByName.values()),
    governance,
  };

  return NextResponse.json(catalog);
}
