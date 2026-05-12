"""
Query router — decides how to handle the incoming query.

Types:
  medicine_name  → user typed a brand/generic name  (e.g. "Dolo 650")
  salt           → user typed an ingredient         (e.g. "Paracetamol 500mg")
  symptom        → free-text symptoms               (e.g. "fever and body pain")
"""
import re

# Salt / chemical suffixes that indicate an ingredient search
_SALT_PATTERNS = re.compile(
    r"\b(mg|mcg|iu|ml|g\b|tablet|syrup|capsule|injection|"
    r"hydrochloride|sodium|potassium|acetate|citrate|sulfate|"
    r"phosphate|maleate|tartrate|gluconate|benzoate)\b",
    re.IGNORECASE,
)

# Symptom indicator words
_SYMPTOM_WORDS = {
    "fever", "pain", "ache", "cold", "cough", "headache", "nausea",
    "vomiting", "diarrhea", "infection", "inflammation", "swelling",
    "allergy", "rash", "itching", "anxiety", "insomnia", "fatigue",
    "weakness", "dizziness", "stomach", "throat", "chest", "joint",
    "muscle", "back", "migraine", "bp", "pressure", "sugar", "diabetes",
    "acidity", "constipation", "indigestion", "gas", "bloating",
}

# Dose pattern like "500mg", "10mg/5ml"
_DOSE_PATTERN = re.compile(r"\d+\s*(mg|mcg|ml|g)\b", re.IGNORECASE)


def classify_query(query: str) -> str:
    """Return 'medicine_name' | 'salt' | 'symptom'."""
    q = query.strip().lower()
    words = set(q.split())

    # If any symptom keyword present → symptom search
    if words & _SYMPTOM_WORDS:
        return "symptom"

    # If dose pattern present → salt search (ingredient lookup)
    if _DOSE_PATTERN.search(q):
        return "salt"

    # If chemical suffix present → salt
    if _SALT_PATTERNS.search(q):
        return "salt"

    # Default: treat as medicine/brand name
    return "medicine_name"
