"""Unit tests for Ed25519 attestation signing/verification and modular pack scaffolding."""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

from chartspec.drift.contracts import check_clinical_contracts
from chartspec.drift.linter import lint_clinical_sql
from chartspec.governance.attestation import (
    build_attestation_receipt,
    verify_attestation_receipt,
)
from chartspec.governance.signing import (
    canonical_receipt_signing_payload,
    generate_ed25519_keypair,
    sign_attestation_receipt,
    verify_attestation_signature,
)
from chartspec.ontology.pack import (
    load_clinical_pack,
    load_clinical_pack_with_addons,
    validate_pack_sql_syntax,
)
from chartspec.ontology.scaffold import scaffold_clinical_pack

ROOT_DIR = Path(__file__).resolve().parent.parent
BASE_SPEC_PATH = ROOT_DIR / "ontology" / "clinical_pack.spec.yaml"


def _sample_receipt() -> dict:
    sql_code = (
        "SELECT i.stay_id, ROUND(i.los::numeric, 2) AS icu_los_days "
        "FROM mimiciv_icu.icustays i ORDER BY i.stay_id LIMIT 2"
    )
    rows = [
        {"stay_id": 31269608, "icu_los_days": 2.45},
        {"stay_id": 39765666, "icu_los_days": 5.10},
    ]
    return build_attestation_receipt(
        question="Sample ICU length of stay",
        sql_code=sql_code,
        rows=rows,
        ontology_sha256="a" * 64,
    )


def test_ed25519_keypair_canonical_payload_and_signature_lifecycle() -> None:
    priv_pem, pub_pem = generate_ed25519_keypair()
    assert "BEGIN PRIVATE KEY" in priv_pem
    assert "BEGIN PUBLIC KEY" in pub_pem

    receipt = _sample_receipt()
    reordered = {k: receipt[k] for k in reversed(list(receipt.keys()))}
    assert canonical_receipt_signing_payload(receipt) == canonical_receipt_signing_payload(
        reordered
    )

    signed = sign_attestation_receipt(receipt, priv_pem, key_id="ci-key-1")
    assert "signature" not in receipt  # input not mutated
    sig = signed["signature"]
    assert sig["alg"] == "Ed25519"
    assert sig["key_id"] == "ci-key-1"
    assert sig["public_key_pem"] == pub_pem
    assert isinstance(sig["sig_b64"], str) and len(sig["sig_b64"]) > 20

    # Canonical payload ignores `signature` field
    assert canonical_receipt_signing_payload(signed) == canonical_receipt_signing_payload(receipt)

    ok_pinned, msg_pinned = verify_attestation_signature(signed, public_key_pem=pub_pem)
    assert ok_pinned is True, msg_pinned
    ok_embedded, msg_embedded = verify_attestation_signature(signed)
    assert ok_embedded is True, msg_embedded

    # Tampering any field invalidates signature
    tampered_q = copy.deepcopy(signed)
    tampered_q["question"] = "Modified question"
    ok_t, _ = verify_attestation_signature(tampered_q, public_key_pem=pub_pem)
    assert ok_t is False

    # Wrong key fails
    _, other_pub = generate_ed25519_keypair()
    ok_wrong_key, _ = verify_attestation_signature(signed, public_key_pem=other_pub)
    assert ok_wrong_key is False

    # Corrupted sig_b64 fails
    bad_sig = copy.deepcopy(signed)
    bad_sig["signature"]["sig_b64"] = "AAAA"
    ok_bad_sig, _ = verify_attestation_signature(bad_sig, public_key_pem=pub_pem)
    assert ok_bad_sig is False


def test_verify_attestation_receipt_ed25519_and_unsigned_backward_compatibility(
    tmp_path: Path,
) -> None:
    priv_pem, pub_pem = generate_ed25519_keypair()
    unsigned_v2 = _sample_receipt()

    # Unsigned v2 remains valid when require_signature=False
    rep_unsigned = verify_attestation_receipt(unsigned_v2)
    assert rep_unsigned["valid"] is True
    assert rep_unsigned["checks"]["signature_valid"] is None

    # Unsigned v1 remains valid when require_signature=False
    unsigned_v1 = copy.deepcopy(unsigned_v2)
    unsigned_v1["schema_version"] = "chartspec-attestation-v1"
    rep_v1 = verify_attestation_receipt(unsigned_v1)
    assert rep_v1["valid"] is True
    assert rep_v1["checks"]["signature_valid"] is None

    # Unsigned receipt fails when require_signature=True
    rep_req = verify_attestation_receipt(unsigned_v2, require_signature=True)
    assert rep_req["valid"] is False
    assert rep_req["checks"]["signature_valid"] is False

    # Signed receipt verifies via dict and file Path
    signed_v2 = sign_attestation_receipt(unsigned_v2, priv_pem)
    rep_signed = verify_attestation_receipt(
        signed_v2,
        public_key_pem=pub_pem,
        require_signature=True,
    )
    assert rep_signed["valid"] is True
    assert rep_signed["checks"]["signature_valid"] is True

    signed_file = tmp_path / "signed_receipt.json"
    signed_file.write_text(json.dumps(signed_v2), encoding="utf-8")
    rep_file = verify_attestation_receipt(signed_file, require_signature=True)
    assert rep_file["valid"] is True
    assert rep_file["checks"]["signature_valid"] is True

    # Tampered metadata fails signature check even if sql_sha256/result_sha256 still match
    tampered = copy.deepcopy(signed_v2)
    tampered["question"] = "Tampered clinical question"
    rep_tampered = verify_attestation_receipt(tampered, public_key_pem=pub_pem)
    assert rep_tampered["valid"] is False
    assert rep_tampered["checks"]["signature_valid"] is False

    # Receipt signed by rogue key fails when verifying against trusted public_key_pem
    rogue_priv, _ = generate_ed25519_keypair()
    rogue_signed = sign_attestation_receipt(unsigned_v2, rogue_priv)
    rep_rogue = verify_attestation_receipt(
        rogue_signed,
        public_key_pem=pub_pem,
        require_signature=True,
    )
    assert rep_rogue["valid"] is False
    assert rep_rogue["checks"]["signature_valid"] is False


def test_scaffold_clinical_pack_generates_valid_pack_contracts_and_tests(tmp_path: Path) -> None:
    generated = scaffold_clinical_pack(
        "aki_kdigo_staging",
        "Acute Kidney Injury (KDIGO)",
        tmp_path,
    )
    assert set(generated.keys()) == {"spec", "contracts", "test"}
    assert generated["spec"].name == "aki_kdigo_staging.spec.yaml"
    assert generated["contracts"].name == "aki_kdigo_staging.contracts.yaml"
    assert generated["test"].name == "test_aki_kdigo_staging_pack.py"
    assert all(p.is_file() for p in generated.values())

    # Loads cleanly via load_clinical_pack & merges cleanly as an add-on pack
    pack = load_clinical_pack(generated["spec"])
    assert validate_pack_sql_syntax(pack) == []
    merged = load_clinical_pack_with_addons(BASE_SPEC_PATH, [generated["spec"]])
    assert len(merged["sql_attributes"]) == 12

    # Passes generated contracts and SQL linter
    contracts_rep = check_clinical_contracts(generated["contracts"], pack)
    assert contracts_rep["status"] == "ok", contracts_rep["findings"]
    for attr in pack["sql_attributes"]:
        lint_rep = lint_clinical_sql(attr["expression"], source=attr["name"])
        assert lint_rep.passed is True
        assert lint_rep.warning_count == 0

    # Generated test module executes cleanly
    spec = importlib.util.spec_from_file_location("test_aki_kdigo_staging_pack", generated["test"])
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.test_aki_kdigo_staging_pack_loads_and_passes_contracts_and_linter()

    # Overwrite protection
    with pytest.raises(FileExistsError):
        scaffold_clinical_pack("aki_kdigo_staging", "Acute Kidney Injury", tmp_path)

    overwritten = scaffold_clinical_pack(
        "aki_kdigo_staging",
        "Acute Kidney Injury Updated",
        tmp_path,
        overwrite=True,
    )
    assert "Acute Kidney Injury Updated" in overwritten["spec"].read_text(encoding="utf-8")

    with pytest.raises(ValueError):
        scaffold_clinical_pack("123-invalid", "Nephrology", tmp_path)
    with pytest.raises(ValueError):
        scaffold_clinical_pack("valid_pack", "   ", tmp_path)
