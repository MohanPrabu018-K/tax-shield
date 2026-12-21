"""Authenticated encryption helpers for DSC & Credential Vault (Phase 9.1).

Uses Fernet (AES-128-CBC + HMAC-SHA256) with HKDF-SHA256 key derivation.
- Production (APP_ENV=production or ENV=production): fails closed if
  VAULT_ENCRYPTION_KEY is missing.
- Dev/Test: derives a deterministic local dev key from JWT_SECRET / SECRET_KEY
  with a warning so encrypted secrets remain decryptable across restarts.
- Explicitly rejects raw private key material (PEM PRIVATE KEY, .pfx, .p12).
"""
from __future__ import annotations

import base64
import logging
import os
import re
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import settings

logger = logging.getLogger("taxshield.vault_crypto")
_WARNED_DEV_KEY = False

_FORBIDDEN_PRIVATE_KEY_PATTERNS = (
    re.compile(r"-----BEGIN", re.IGNORECASE),
    re.compile(r"PRIVATE\s+KEY", re.IGNORECASE),
    re.compile(r"\.pfx\b", re.IGNORECASE),
    re.compile(r"\.p12\b", re.IGNORECASE),
)


def _is_production() -> bool:
    app_env = (os.environ.get("APP_ENV") or "").strip().lower()
    env = (os.environ.get("ENV") or "").strip().lower()
    return app_env == "production" or env == "production"


def _derive_fernet_key(raw_secret: str, *, salt: bytes) -> bytes:
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        info=b"taxshield-dsc-vault-fernet-v1",
    )
    derived = hkdf.derive(raw_secret.encode("utf-8"))
    return base64.urlsafe_b64encode(derived)


def _get_fernet() -> Fernet:
    global _WARNED_DEV_KEY

    configured: Optional[str] = (
        os.environ.get("VAULT_ENCRYPTION_KEY")
        or getattr(settings, "VAULT_ENCRYPTION_KEY", None)
    )
    if configured and configured.strip():
        raw = configured.strip()
        try:
            return Fernet(raw.encode("utf-8"))
        except Exception:
            return Fernet(_derive_fernet_key(raw, salt=b"taxshield-vault-hkdf-v1"))

    if _is_production():
        raise RuntimeError(
            "VAULT_ENCRYPTION_KEY is required in production and cannot be omitted."
        )

    dev_seed = (
        os.environ.get("JWT_SECRET")
        or getattr(settings, "SECRET_KEY", None)
        or "dev-secret-key-change-in-production"
    )
    if not _WARNED_DEV_KEY:
        logger.warning(
            "VAULT_ENCRYPTION_KEY is not set; using deterministic dev key derived from JWT_SECRET/SECRET_KEY."
        )
        _WARNED_DEV_KEY = True
    return Fernet(_derive_fernet_key(dev_seed, salt=b"taxshield-dev-vault-salt-v1"))


def contains_private_key_material(secret: str) -> bool:
    """Return True if input appears to contain raw private key or PKCS#12 material."""
    if not secret:
        return False
    return any(pat.search(secret) for pat in _FORBIDDEN_PRIVATE_KEY_PATTERNS)


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a credential/token secret after rejecting raw private key material."""
    if not isinstance(plaintext, str) or not plaintext.strip():
        raise ValueError("Secret value must be a non-empty string")
    if contains_private_key_material(plaintext):
        raise ValueError(
            "Raw private key material (-----BEGIN, PRIVATE KEY, .pfx, .p12) is not permitted in the vault"
        )
    f = _get_fernet()
    return f.encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt a vault secret; raises ValueError on invalid token or key mismatch."""
    if not isinstance(ciphertext, str) or not ciphertext.strip():
        raise ValueError("Encrypted secret must be a non-empty string")
    f = _get_fernet()
    try:
        return f.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Unable to decrypt vault secret (invalid ciphertext or key)") from exc


def mask_secret(secret: Optional[str], visible_tail: int = 4) -> str:
    """Return a masked representation preserving at most `visible_tail` trailing chars."""
    if not secret:
        return ""
    if visible_tail <= 0 or len(secret) <= visible_tail:
        return "*" * len(secret)
    masked_len = min(max(len(secret) - visible_tail, 4), 12)
    return ("*" * masked_len) + secret[-visible_tail:]
