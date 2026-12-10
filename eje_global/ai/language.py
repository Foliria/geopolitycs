"""Detección ligera y determinista de idioma para enrutamiento editorial."""

from __future__ import annotations

import re

try:
    from langdetect import DetectorFactory, LangDetectException, detect, detect_langs

    DetectorFactory.seed = 0
except ImportError:  # pragma: no cover - fallback defensivo
    detect = None
    detect_langs = None
    LangDetectException = Exception

_ES_STOPWORDS = {
    "el", "la", "los", "las", "de", "del", "en", "que", "por", "para", "con",
    "una", "uno", "sobre", "tras", "ante", "entre", "desde", "como", "mas",
    "pero", "sus", "este", "esta", "contra", "hacia", "segun", "pais", "paises",
}
_EN_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "after", "over", "into",
    "says", "will", "are", "amid", "this", "their", "have", "has", "was",
    "were", "about", "against", "under", "talks", "deal", "warns", "by",
    "its", "out", "may", "back", "new", "could", "would", "should",
}
_FR_STOPWORDS = {
    "le", "les", "des", "une", "dans", "pour", "avec", "sur", "aux", "est",
    "qui", "par", "pas", "plus", "apres", "contre", "etre", "selon",
}
_PT_STOPWORDS = {
    "nao", "uma", "dos", "das", "pelo", "pela", "com", "para", "mais",
    "como", "apos", "sobre", "entre", "paises", "governo", "diz",
}
_DE_STOPWORDS = {
    "der", "die", "das", "und", "mit", "von", "zu", "den", "des", "im",
    "ein", "eine", "nicht", "auf", "fur", "nach", "uber", "aus", "bei",
}
_IT_STOPWORDS = {
    "il", "gli", "dello", "della", "delle", "degli", "nel", "nella", "che",
    "non", "per", "con", "sul", "sulla", "dopo", "contro", "governo", "nuovo",
}
_TR_STOPWORDS = {
    "ve", "bir", "icin", "ile", "olarak", "daha", "sonra", "karsi", "yeni",
    "devlet", "hukumet", "basbakan", "cumhurbaskani", "bakan",
}
_ES_EXCLUSIVE_STOPWORDS = {
    "el", "los", "las", "del", "por", "para", "con", "una", "sobre", "tras",
    "ante", "entre", "desde", "pero", "sus", "este", "esta", "contra",
    "hacia", "segun", "pais", "paises", "gobierno", "acuerdo",
}
_ES_UNIQUE_CHARS_RE = re.compile(r"[ñ¿¡]", re.IGNORECASE)
_ES_DIACRITICS_RE = re.compile(r"[áéíóúüñ¿¡]", re.IGNORECASE)
_FR_DIACRITICS_RE = re.compile(r"[àâçèêëîïôùûœ]", re.IGNORECASE)
_PT_DIACRITICS_RE = re.compile(r"[ãõçêô]", re.IGNORECASE)
_DE_DIACRITICS_RE = re.compile(r"[äöüÄÖÜß]")
_TR_DIACRITICS_RE = re.compile(r"[ğĞıİşŞ]")
_EN_GERUND_RE = re.compile(r"\b[a-z]{4,}ing\b")

_JA_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_KO_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_ZH_HAN_RE = re.compile(r"[\u4e00-\u9fff]")
_HI_DEVANAGARI_RE = re.compile(r"[\u0900-\u097f]")
_CYRILLIC_RE = re.compile(r"[\u0400-\u04ff]")
_UK_SPECIFIC_RE = re.compile(r"[іїєґІЇЄҐ]")
_ARABIC_SCRIPT_RE = re.compile(r"[\u0600-\u06ff]")
_FA_SPECIFIC_RE = re.compile(r"[پچژگکی]")


def _normalize_code(code: str | None) -> str:
    if not code:
        return "es"
    cleaned = code.strip().lower().split("-")[0].split("_")[0]
    return cleaned if re.match(r"^[a-z]{2,3}$", cleaned) else "es"


def _detect_non_latin_script(text: str, feed_hint: str | None = None) -> str | None:
    """Identifica de forma determinista alfabetos no latinos incluso en titulares cortos."""
    hint = _normalize_code(feed_hint) if feed_hint else None
    if _JA_KANA_RE.search(text):
        return "ja"
    if _KO_HANGUL_RE.search(text):
        return "ko"
    if _ZH_HAN_RE.search(text):
        return "ja" if hint == "ja" else "zh"
    if _HI_DEVANAGARI_RE.search(text):
        return "hi"
    if _CYRILLIC_RE.search(text):
        if _UK_SPECIFIC_RE.search(text) or hint == "uk":
            return "uk"
        return "ru"
    if _ARABIC_SCRIPT_RE.search(text):
        if _FA_SPECIFIC_RE.search(text) or hint == "fa":
            return "fa"
        return "ar"
    return None


def _heuristic_language(text: str, feed_hint: str | None = None) -> str:
    non_latin = _detect_non_latin_script(text, feed_hint=feed_hint)
    if non_latin:
        return non_latin

    tokens = set(re.findall(r"[a-zA-Z]{2,}", text.lower()))
    es_score = len(tokens & _ES_STOPWORDS) + (2 if _ES_UNIQUE_CHARS_RE.search(text) else 0)
    en_score = len(tokens & _EN_STOPWORDS)
    fr_score = len(tokens & _FR_STOPWORDS) + (2 if _FR_DIACRITICS_RE.search(text) else 0)
    pt_score = len(tokens & _PT_STOPWORDS) + (2 if _PT_DIACRITICS_RE.search(text) else 0)
    de_score = len(tokens & _DE_STOPWORDS) + (2 if _DE_DIACRITICS_RE.search(text) else 0)
    it_score = len(tokens & _IT_STOPWORDS)
    tr_score = len(tokens & _TR_STOPWORDS) + (2 if _TR_DIACRITICS_RE.search(text) else 0)

    ranked = sorted(
        [
            ("es", es_score),
            ("en", en_score),
            ("fr", fr_score),
            ("pt", pt_score),
            ("de", de_score),
            ("it", it_score),
            ("tr", tr_score),
        ],
        key=lambda item: item[1],
        reverse=True,
    )
    if ranked[0][1] >= 2 and ranked[0][1] > ranked[1][1]:
        return ranked[0][0]
    if feed_hint:
        return _normalize_code(feed_hint)
    if ranked[0][1] > 0:
        return ranked[0][0]
    return "es"


def detect_language(text: str, *, feed_hint: str | None = None) -> str:
    """Detecta código ISO 639-1 ('es', 'en', 'fr', 'pt', 'ar', 'ru', 'zh', ...) de forma determinista."""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip()
    if not cleaned:
        return _normalize_code(feed_hint)
    non_latin = _detect_non_latin_script(cleaned, feed_hint=feed_hint)
    if non_latin:
        return non_latin
    if len(cleaned) < 25 or detect is None:
        return _heuristic_language(cleaned, feed_hint=feed_hint)
    probs: dict[str, float] = {}
    try:
        if detect_langs is not None:
            candidates = detect_langs(cleaned)
            probs = {_normalize_code(item.lang): float(item.prob) for item in candidates}
            lang = _normalize_code(candidates[0].lang) if candidates else _normalize_code(str(detect(cleaned)))
        else:
            lang = _normalize_code(str(detect(cleaned)))
    except LangDetectException:
        return _heuristic_language(cleaned, feed_hint=feed_hint)

    tokens = set(re.findall(r"[a-zA-Z]{2,}", cleaned.lower()))
    has_non_es_diacritics = bool(
        _FR_DIACRITICS_RE.search(cleaned)
        or _PT_DIACRITICS_RE.search(cleaned)
        or _DE_DIACRITICS_RE.search(cleaned)
        or _TR_DIACRITICS_RE.search(cleaned)
    )

    # Protección contra titulares en inglés con varios nombres propios hispanos (p. ej. Venezuela/González/Havana)
    if lang != "en" and probs.get("en", 0.0) >= 0.15 and not has_non_es_diacritics and not _ES_UNIQUE_CHARS_RE.search(cleaned):
        es_hits = len(tokens & _ES_STOPWORDS)
        en_hits = len(tokens & _EN_STOPWORDS)
        has_en_gerund = bool(_EN_GERUND_RE.search(cleaned.lower()))
        if es_hits == 0 and (en_hits >= 2 or (en_hits >= 1 and has_en_gerund)):
            return "en"

    # Protección contra falsos positivos en titulares cortos en castellano con siglas extranjeras
    if lang != "es":
        es_exclusive_hits = len(tokens & _ES_EXCLUSIVE_STOPWORDS)
        if not has_non_es_diacritics and (
            _ES_UNIQUE_CHARS_RE.search(cleaned)
            or (_ES_DIACRITICS_RE.search(cleaned) and es_exclusive_hits >= 2)
        ):
            return "es"

    # Si hay pista del feed y langdetect duda con un idioma inesperado (p. ej. italiano -> esloveno)
    if feed_hint:
        hint = _normalize_code(feed_hint)
        if lang != hint and (
            probs.get(hint, 0.0) >= 0.15
            or (
                lang not in {"es", "en", "fr", "pt", "de", "it", "tr"}
                and _heuristic_language(cleaned, feed_hint=hint) == hint
            )
        ):
            return hint
    return lang


def detect_item_language(
    title: str,
    description: str = "",
    *,
    feed_hint: str | None = None,
) -> str:
    """Detecta idioma de una noticia evitando que plantillas genéricas en español oculten titulares extranjeros."""
    clean_title = re.sub(r"\s+", " ", (title or "")).strip()
    clean_desc = re.sub(r"\s+", " ", (description or "")).strip()
    if clean_desc.lower().startswith("lectura editorial de los reportes enlazados"):
        clean_desc = ""
    if clean_title and len(clean_title) >= 25:
        title_lang = detect_language(clean_title, feed_hint=feed_hint)
        if title_lang != "es" and not clean_desc:
            return title_lang
        if title_lang != "es" and clean_desc:
            desc_lang = detect_language(clean_desc, feed_hint=feed_hint)
            if desc_lang == title_lang:
                return title_lang
    combined = f"{clean_title} {clean_desc}".strip()
    return detect_language(combined, feed_hint=feed_hint)


def should_route_to_global(language_code: str | None) -> bool:
    """True cuando el idioma detectado no es español (enrutamiento obligatorio a Agenda Global)."""
    return _normalize_code(language_code) != "es"
