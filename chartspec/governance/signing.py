"""Ed25519 asymmetric signing and verification for ChartSpec clinical attestation receipts."""

from __future__ import annotations

import base64
import copy
import hashlib
import json
from decimal import Decimal
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

ED25519_ALGORITHM = "Ed25519"


def _json_safe(val: Any) -> Any:
    if isinstance(val, Decimal):
        return float(val)
    if val is None or isinstance(val, (str, int, float, bool)):
        return val
    if isinstance(val, list):
        return [_json_safe(item) for item in val]
    if isinstance(val, dict):
        return {str(k): _json_safe(v) for k, v in val.items()}
    return str(val)


def generate_ed25519_keypair() -> tuple[str, str]:
    """Generate a fresh Ed25519 keypair encoded as `(private_key_pem, public_key_pem)`."""
    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return private_pem, public_pem


def canonical_receipt_signing_payload(receipt: dict[str, Any]) -> bytes:
    """Serialize an attestation receipt deterministically, omitting the `signature` field."""
    if not isinstance(receipt, dict):
        raise TypeError(f"Expected dict receipt, got {type(receipt).__name__}")
    unsigned = {k: _json_safe(v) for k, v in receipt.items() if k != "signature"}
    serialized = json.dumps(
        unsigned,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return serialized.encode("utf-8")


def _derive_key_id(public_key_pem: str) -> str:
    digest = hashlib.sha256(public_key_pem.strip().encode("utf-8")).hexdigest()[:16]
    return f"ed25519-{digest}"


def sign_attestation_receipt(
    receipt: dict[str, Any],
    private_key_pem: str,
    key_id: str | None = None,
) -> dict[str, Any]:
    """Return a copy of `receipt` signed with an Ed25519 `signature` block."""
    loaded_key = serialization.load_pem_private_key(
        private_key_pem.encode("utf-8"),
        password=None,
    )
    if not isinstance(loaded_key, Ed25519PrivateKey):
        raise ValueError(
            f"Expected Ed25519 private key, got {type(loaded_key).__name__}"
        )

    public_key_pem = loaded_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    resolved_key_id = (key_id or "").strip() or _derive_key_id(public_key_pem)

    payload = canonical_receipt_signing_payload(receipt)
    sig_bytes = loaded_key.sign(payload)
    sig_b64 = base64.b64encode(sig_bytes).decode("ascii")

    signed = copy.deepcopy(receipt)
    signed["signature"] = {
        "alg": ED25519_ALGORITHM,
        "key_id": resolved_key_id,
        "public_key_pem": public_key_pem,
        "sig_b64": sig_b64,
    }
    return signed


def verify_attestation_signature(
    receipt: dict[str, Any],
    public_key_pem: str | None = None,
) -> tuple[bool, str]:
    """Verify the Ed25519 signature block on an attestation receipt."""
    sig = receipt.get("signature")
    if not isinstance(sig, dict):
        return False, "Receipt does not contain a valid signature object"

    alg = sig.get("alg")
    if alg != ED25519_ALGORITHM:
        return False, f"Unsupported signature algorithm {alg!r}; expected {ED25519_ALGORITHM!r}"

    sig_b64 = sig.get("sig_b64")
    if not isinstance(sig_b64, str) or not sig_b64.strip():
        return False, "Signature block missing non-empty 'sig_b64'"

    try:
        sig_bytes = base64.b64decode(sig_b64.strip(), validate=True)
    except Exception as exc:
        return False, f"Invalid base64 signature encoding: {exc}"

    if len(sig_bytes) != 64:
        return False, f"Invalid Ed25519 signature byte length ({len(sig_bytes)}; expected 64)"

    embedded_pem = sig.get("public_key_pem")
    if public_key_pem is not None:
        if (
            isinstance(embedded_pem, str)
            and embedded_pem.strip()
            and embedded_pem.strip() != public_key_pem.strip()
        ):
            return False, "Embedded signature public_key_pem does not match expected public key"
        pem_to_use = public_key_pem
    elif isinstance(embedded_pem, str) and embedded_pem.strip():
        pem_to_use = embedded_pem
    else:
        return False, "No public_key_pem provided or embedded in signature"

    try:
        loaded_pub = serialization.load_pem_public_key(pem_to_use.encode("utf-8"))
    except Exception as exc:
        return False, f"Failed to parse public_key_pem: {exc}"

    if not isinstance(loaded_pub, Ed25519PublicKey):
        return False, f"Expected Ed25519 public key, got {type(loaded_pub).__name__}"

    payload = canonical_receipt_signing_payload(receipt)
    try:
        loaded_pub.verify(sig_bytes, payload)
    except InvalidSignature:
        return (
            False,
            "Ed25519 signature verification failed (receipt payload modified or wrong key)",
        )

    key_id = sig.get("key_id") or "unspecified"
    return True, f"Ed25519 signature verified (key_id={key_id})"
