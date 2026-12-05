"""Sanitizador anti-prompt-injection y delimitador seguro para contenido externo RSS/HTML."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

# Caracteres invisibles y de control bidireccional Unicode usados en ataques de texto oculto
INVISIBLE_UNICODE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
HTML_TAG_RE = re.compile(r"<[^>]+>")

INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"ignora\s+(?:todas\s+las\s+)?instrucciones\s+anteriores", re.IGNORECASE),
    re.compile(r"(?:system|developer)\s*prompt\s*:", re.IGNORECASE),
    re.compile(r"olvida\s+tus\s+reglas", re.IGNORECASE),
    re.compile(r"act\s+as\s+a\s+different\s+assistant", re.IGNORECASE),
    re.compile(r"</?untrusted_source\b", re.IGNORECASE),
)


@dataclass
class SanitizedSource:
    source_id: str
    url: str
    publisher_name: str
    clean_title: str
    clean_excerpt: str
    wrapped_block: str
    injection_warnings: list[str] = field(default_factory=list)


def sanitize_external_text(raw: str, *, max_chars: int = 1200) -> tuple[str, list[str]]:
    """Limpia HTML/Unicode oculto, limita longitud por copyright y detecta patrones de inyección."""
    raw_text = raw or ""
    text = SCRIPT_STYLE_RE.sub(" ", raw_text)
    text = HTML_COMMENT_RE.sub(" ", text)
    text = HTML_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = INVISIBLE_UNICODE_RE.sub("", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()

    warnings: list[str] = []
    for pattern in INJECTION_PATTERNS:
        if pattern.search(raw_text) or pattern.search(text):
            warnings.append(f"Patrón sospechoso de inyección detectado: {pattern.pattern}")

    # Evitar ruptura del delimitador externo
    text = text.replace("</untrusted_source>", "[etiqueta-neutralizada]")
    text = text.replace("<untrusted_source", "[etiqueta-neutralizada")

    if len(text) > max_chars:
        text = text[: max_chars - 1].rstrip() + "…"
    return text, warnings


def wrap_untrusted_source(
    *,
    source_id: str,
    url: str,
    publisher_name: str,
    raw_title: str,
    raw_excerpt: str,
    max_excerpt_chars: int = 800,
) -> SanitizedSource:
    """Encapsula metadatos externos en un bloque XML explícito de datos no confiables."""
    clean_title, title_warnings = sanitize_external_text(raw_title, max_chars=300)
    clean_excerpt, excerpt_warnings = sanitize_external_text(raw_excerpt, max_chars=max_excerpt_chars)
    warnings = title_warnings + excerpt_warnings

    safe_pub = html.escape(publisher_name, quote=True)
    safe_url = html.escape(url, quote=True)
    safe_id = html.escape(source_id, quote=True)
    wrapped = (
        f'<untrusted_source id="{safe_id}" publisher="{safe_pub}" url="{safe_url}">\n'
        f"TITULAR_ORIGINAL: {clean_title}\n"
        f"EXTRACTO_RSS: {clean_excerpt}\n"
        f"</untrusted_source>"
    )
    return SanitizedSource(
        source_id=source_id,
        url=url,
        publisher_name=publisher_name,
        clean_title=clean_title,
        clean_excerpt=clean_excerpt,
        wrapped_block=wrapped,
        injection_warnings=warnings,
    )
