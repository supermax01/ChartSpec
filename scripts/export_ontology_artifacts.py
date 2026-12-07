"""Export ChartSpec clinical ontology artifacts (live REST export or offline preview)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from chartspec.ontology.pack import (  # noqa: E402
    build_eval_custom_analyses_json,
    build_eval_metadata_json,
    build_offline_native_yaml,
    load_clinical_pack,
    validate_pack_sql_syntax,
)
from scripts.apply_clinical_ontology import _is_local_url, sign_in_session  # noqa: E402


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sync_local_pack_exports(pack: dict, *, include_preview: bool = False) -> dict[str, str]:
    """Write eval metadata/custom_analyses JSON (plus optional offline preview YAML)."""
    artifacts: dict[str, str] = {}
    if include_preview:
        exports_dir = ROOT_DIR / "ontology" / "exports"
        exports_dir.mkdir(parents=True, exist_ok=True)
        preview_yaml_path = exports_dir / "clinical-ontology.preview.yaml"
        preview_bytes = build_offline_native_yaml(pack).encode("utf-8")
        preview_yaml_path.write_bytes(preview_bytes)
        artifacts[str(preview_yaml_path.relative_to(ROOT_DIR))] = _sha256_bytes(preview_bytes)

    dataset_dir = ROOT_DIR / "eval" / "datasets" / "mimic_icu_clinical"
    dataset_dir.mkdir(parents=True, exist_ok=True)
    metadata_path = dataset_dir / "metadata.json"
    analyses_path = dataset_dir / "custom_analyses.json"

    metadata_bytes = (
        json.dumps(build_eval_metadata_json(pack), indent=2) + "\n"
    ).encode("utf-8")
    analyses_bytes = (
        json.dumps(build_eval_custom_analyses_json(pack), indent=2) + "\n"
    ).encode("utf-8")
    metadata_path.write_bytes(metadata_bytes)
    analyses_path.write_bytes(analyses_bytes)

    artifacts[str(metadata_path.relative_to(ROOT_DIR))] = _sha256_bytes(metadata_bytes)
    artifacts[str(analyses_path.relative_to(ROOT_DIR))] = _sha256_bytes(analyses_bytes)
    return artifacts


def export_offline_preview(spec_path: Path) -> dict:
    pack = load_clinical_pack(spec_path)
    errors = validate_pack_sql_syntax(pack)
    if errors:
        raise ValueError("Invalid SQL in clinical pack:\n" + "\n".join(errors))

    local_hashes = _sync_local_pack_exports(pack, include_preview=True)

    receipt = {
        "mode": "offline_preview_pending_live_export",
        "pack_name": pack["pack_name"],
        "version": pack["version"],
        "terms_count": len(pack["terms"]),
        "sql_attributes_count": len(pack["sql_attributes"]),
        "artifacts": local_hashes,
    }
    receipt_path = ROOT_DIR / "ontology" / "provenance_receipt.json"
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def export_live(spec_path: Path, api_url: str, api_token: str, email: str, password: str) -> dict:
    pack = load_clinical_pack(spec_path)
    errors = validate_pack_sql_syntax(pack)
    if errors:
        raise ValueError("Invalid SQL in clinical pack:\n" + "\n".join(errors))

    local_hashes = _sync_local_pack_exports(pack)
    exports_dir = ROOT_DIR / "ontology" / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)

    headers = {"x-api-key": api_token} if api_token else {}
    with httpx.Client(
        base_url=api_url,
        headers=headers,
        timeout=120.0,
        trust_env=not _is_local_url(api_url),
    ) as client:
        if not api_token:
            sign_in_session(client, email, password)

        # Note: Auto Ontology's ExportRequest validator enforces include_ontology=False
        # for format="auto_ontology" (include_ontology=True applies only to format="ossie"
        # ZIP bundles); native YAML already includes the full semantic_layer + data_layer.
        native_resp = client.post(
            "/api/model/export",
            json={"databases": [], "format": "auto_ontology", "include_ontology": False},
        )
        native_resp.raise_for_status()
        native_path = exports_dir / "clinical-ontology.native.yaml"
        native_path.write_bytes(native_resp.content)

        ossie_resp = client.post(
            "/api/model/export",
            json={"databases": [], "format": "ossie", "include_ontology": True},
        )
        ossie_resp.raise_for_status()
        ossie_path = exports_dir / "clinical-ontology.ossie.zip"
        ossie_path.write_bytes(ossie_resp.content)

    receipt = {
        "mode": "live_auto_ontology_export",
        "pack_name": pack["pack_name"],
        "version": pack["version"],
        "terms_count": len(pack["terms"]),
        "sql_attributes_count": len(pack["sql_attributes"]),
        "artifacts": {
            str(native_path.relative_to(ROOT_DIR)): _sha256_bytes(native_resp.content),
            str(ossie_path.relative_to(ROOT_DIR)): _sha256_bytes(ossie_resp.content),
            **local_hashes,
        },
    }
    receipt_path = ROOT_DIR / "ontology" / "provenance_receipt.json"
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main() -> None:
    env_path = ROOT_DIR / ".env"
    fallback_path = ROOT_DIR / ".env.example"
    cfg = {
        **(dotenv_values(fallback_path) if fallback_path.exists() else {}),
        **(dotenv_values(env_path) if env_path.exists() else {}),
    }

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--spec",
        type=Path,
        default=ROOT_DIR / "ontology" / "clinical_pack.spec.yaml",
    )
    parser.add_argument("--offline-preview", action="store_true")
    parser.add_argument(
        "--api-url",
        default=os.environ.get("APP_URL") or cfg.get("APP_URL") or "http://localhost:3000",
    )
    parser.add_argument("--api-token", default=os.environ.get("AUTO_ONTOLOGY_API_TOKEN", ""))
    parser.add_argument(
        "--email",
        default=os.environ.get("AUTO_ONTOLOGY_ADMIN_EMAIL")
        or cfg.get("AUTO_ONTOLOGY_ADMIN_EMAIL")
        or "admin@chartspec.local",
    )
    parser.add_argument(
        "--password",
        default=os.environ.get("AUTO_ONTOLOGY_ADMIN_PASSWORD")
        or cfg.get("AUTO_ONTOLOGY_ADMIN_PASSWORD")
        or "",
    )
    args = parser.parse_args()

    if args.offline_preview:
        receipt = export_offline_preview(args.spec)
    else:
        receipt = export_live(args.spec, args.api_url, args.api_token, args.email, args.password)
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
