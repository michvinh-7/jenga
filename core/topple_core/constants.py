"""Scoring constants shared with core-ts/src/constants.ts (single source per language)."""

CONTEXT_DENT = 0.4
STABLE_MIN = 0.75
WOBBLE_MIN = 0.40

# Citation health by status; "unresolved" is unscored (None).
HEALTH: dict[str, float | None] = {
    "ok": 1.0,
    "corrected": 0.7,
    "concern": 0.5,
    "retracted": 0.0,
    "not_found": 0.0,
    "unresolved": None,
}

# Support grade by verdict; "cant_verify" is excluded from scoring (None).
GRADE: dict[str, float | None] = {
    "supported": 1.0,
    "partly": 0.6,
    "contradicted": 0.0,
    "cant_verify": None,
}
