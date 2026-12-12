import base64
import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_NONCE_BYTES = 12


def _derive_key(secret: str) -> bytes:
    """把任意长度密钥串派生为 AES-256 所需 32 字节。"""
    return hashlib.sha256(secret.encode("utf-8")).digest()


def encrypt_text(plaintext: str, secret: str) -> tuple[str, str]:
    """AES-256-GCM 加密，返回 (密文 base64, nonce base64)。"""
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(_derive_key(secret)).encrypt(nonce, plaintext.encode("utf-8"), None)
    return (
        base64.b64encode(ciphertext).decode("ascii"),
        base64.b64encode(nonce).decode("ascii"),
    )


def decrypt_text(ciphertext: str, nonce: str, secret: str) -> str:
    plaintext = AESGCM(_derive_key(secret)).decrypt(
        base64.b64decode(nonce), base64.b64decode(ciphertext), None
    )
    return plaintext.decode("utf-8")
