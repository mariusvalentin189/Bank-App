"""Password hashing, recovery-code hashing, and account number generation."""

import hashlib
import hmac
import secrets

ALGORITHM = "pbkdf2_sha256"
ITERATIONS = 200_000


def hash_password(password: str) -> str:
    """Hash a password with PBKDF2-SHA256 and a random salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return f"{ALGORITHM}${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Check a password against a stored hash. Returns False for malformed hashes."""
    try:
        algorithm, iterations, salt_hex, digest_hex = stored.split("$")
        if algorithm != ALGORITHM:
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
    except (AttributeError, ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def hash_recovery_code(code: str) -> str:
    """Hash a recovery code for storage. The code is random, so SHA-256 is enough."""
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def generate_account_number(existing: set[str]) -> str:
    """Return a new unique 16-digit account number starting with 40."""
    while True:
        number = "40" + "".join(secrets.choice("0123456789") for _ in range(14))
        if number not in existing:
            return number
