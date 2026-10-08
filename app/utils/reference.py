# app/utils/reference.py
import uuid

def generate_payment_reference(prefix: str = "TX") -> str:
    """Generates a unique payment reference string."""
    random_hex = uuid.uuid4().hex[:12].upper()
    return f"{prefix}-{random_hex}"