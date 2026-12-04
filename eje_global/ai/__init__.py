"""Módulo de IA asistida (Gemini sin API), sanitización anti-inyección y validación de Etapa 9."""

from eje_global.ai.sanitizer import SanitizedSource, sanitize_external_text, wrap_untrusted_source
from eje_global.ai.validator_stage9 import validate_v3_event

__all__ = [
    "SanitizedSource",
    "sanitize_external_text",
    "wrap_untrusted_source",
    "validate_v3_event",
]
