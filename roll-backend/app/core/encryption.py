"""Authenticated field-level encryption (AES-256-GCM) and blind indexing."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings

ENVELOPE_PREFIX = "enc:v1:"
_NONCE_LEN = 12


def _b64_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _b64_decode(encoded: str) -> bytes:
    return base64.urlsafe_b64decode(encoded.encode("ascii"))


def encrypt_field(plaintext: str, *, aad: str = "") -> str:
    """Encrypt a UTF-8 string with AES-256-GCM and bind optional AAD."""
    key = get_settings().effective_encryption_key
    nonce = os.urandom(_NONCE_LEN)
    aad_bytes = aad.encode("utf-8") if aad else None
    ciphertext = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), aad_bytes)
    return f"{ENVELOPE_PREFIX}{_b64_encode(nonce)}:{_b64_encode(ciphertext)}"


def decrypt_field(value: str | None, *, aad: str = "") -> str | None:
    """Decrypt an AES-256-GCM field envelope; pass through unencrypted legacy text."""
    if value is None:
        return None
    if not value.startswith(ENVELOPE_PREFIX):
        return value

    payload = value[len(ENVELOPE_PREFIX) :]
    nonce_b64, sep, ct_b64 = payload.partition(":")
    if not sep or not nonce_b64 or not ct_b64:
        raise ValueError("Malformed encrypted field envelope")

    key = get_settings().effective_encryption_key
    aad_bytes = aad.encode("utf-8") if aad else None
    try:
        nonce = _b64_decode(nonce_b64)
        ciphertext = _b64_decode(ct_b64)
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, aad_bytes)
    except (InvalidTag, ValueError) as exc:
        raise ValueError("Failed to decrypt or authenticate protected field") from exc

    return plaintext.decode("utf-8")


def blind_index(value: str, *, context: str = "email") -> str:
    """Return a deterministic keyed HMAC-SHA256 digest for searching encrypted PII."""
    normalized = value.strip().lower()
    key = get_settings().effective_blind_index_key
    msg = f"{context}:{normalized}".encode("utf-8")
    return hmac.new(key, msg, hashlib.sha256).hexdigest()
