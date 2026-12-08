import secrets
from datetime import datetime, timezone

# Unambiguous alphabet (no 0/O, 1/I/L) so codes are easy to read over the phone.
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_RANDOM_PART_LENGTH = 8  # 31^8 ≈ 8.5e11 possibilities per year


def generate_reference_code() -> str:
    """Server-only booking reference: keeps the existing EEL-YYYY- prefix."""
    year = datetime.now(timezone.utc).year
    random_part = "".join(secrets.choice(_ALPHABET) for _ in range(_RANDOM_PART_LENGTH))
    return f"EEL-{year}-{random_part}"
