"""Motor parametrizable de perfilado, búsqueda y puntuación de afinidad para imágenes CC0 / Dominio Público."""

from __future__ import annotations

import html
import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from eje_global import CONFIG_DIR
from eje_global.images import ALLOWED_IMAGE_LICENSE_SET, is_valid_http_url

DEFAULT_AFFINITY_CONFIG_PATH = CONFIG_DIR / "image_affinity.json"
DEFAULT_TAXONOMY_PATH = CONFIG_DIR / "taxonomy.json"

ProviderName = Literal["wikimedia", "openverse"]

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WORD_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "that", "this", "into", "over", "after",
    "amid", "near", "says", "said", "will", "new", "more", "about", "under", "between",
    "para", "por", "con", "sin", "sobre", "tras", "entre", "desde", "hacia", "ante",
    "como", "que", "los", "las", "del", "una", "uno", "unos", "unas", "este", "esta",
    "estos", "estas", "sus", "mas", "pero", "donde", "cuando", "segun", "durante",
    "contra", "bajo", "frente", "nuevo", "nueva", "nuevos", "nuevas", "pais", "paises",
    "gobierno", "gobiernos", "estado", "estados", "internacional", "regional", "mundial",
})


class QualityGatesConfig(BaseModel):
    min_width: int = Field(default=800, ge=1)
    min_height: int = Field(default=450, ge=1)
    min_aspect_ratio: float = Field(default=1.15, gt=0.0)
    max_aspect_ratio: float = Field(default=2.6, gt=0.0)
    max_candidates_per_provider: int = Field(default=12, ge=1, le=50)
    top_k: int = Field(default=5, ge=1, le=20)
    max_queries_per_event: int = Field(default=3, ge=1, le=8)
    blocked_extensions: list[str] = Field(
        default_factory=lambda: [".svg", ".gif", ".ico", ".bmp", ".tif", ".tiff", ".pdf"]
    )

    @model_validator(mode="after")
    def validate_aspect_range(self) -> "QualityGatesConfig":
        if self.min_aspect_ratio > self.max_aspect_ratio:
            raise ValueError("min_aspect_ratio no puede ser mayor que max_aspect_ratio.")
        return self


class ThresholdsConfig(BaseModel):
    min_suggest_score: float = Field(default=0.35, ge=0.0, le=1.0)
    min_auto_select_score: float = Field(default=0.62, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_order(self) -> "ThresholdsConfig":
        if self.min_suggest_score > self.min_auto_select_score:
            raise ValueError("min_suggest_score no puede superar min_auto_select_score.")
        return self


class ScoringWeightsConfig(BaseModel):
    geography: float = Field(default=0.35, ge=0.0, le=1.0)
    theme: float = Field(default=0.30, ge=0.0, le=1.0)
    actors: float = Field(default=0.15, ge=0.0, le=1.0)
    source_priority: float = Field(default=0.10, ge=0.0, le=1.0)
    technical_quality: float = Field(default=0.10, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_sum(self) -> "ScoringWeightsConfig":
        total = (
            self.geography
            + self.theme
            + self.actors
            + self.source_priority
            + self.technical_quality
        )
        if abs(total - 1.0) > 0.01:
            raise ValueError(
                f"La suma de scoring_weights debe ser 1.0 (actual: {total:.4f})."
            )
        return self


class PenaltiesConfig(BaseModel):
    soft_term_penalty: float = Field(default=0.25, ge=0.0, le=1.0)
    max_soft_penalty: float = Field(default=0.50, ge=0.0, le=1.0)
    hard_exclude_terms: list[str] = Field(default_factory=list)
    soft_penalty_terms: list[str] = Field(default_factory=list)


class CorridorTopicRule(BaseModel):
    id: str = Field(min_length=2)
    triggers: list[str] = Field(min_length=1)
    visual_queries: list[str] = Field(min_length=1)
    geography_tags: list[str] = Field(default_factory=list)
    theme_tags: list[str] = Field(default_factory=list)


class ImageAffinityConfig(BaseModel):
    """Esquema validado de `config/image_affinity.json`."""

    schema_version: Literal[1] = 1
    description: str = ""
    enabled_providers: list[ProviderName] = Field(default_factory=lambda: ["wikimedia", "openverse"])
    allowed_licenses: list[str] = Field(default_factory=list)
    quality_gates: QualityGatesConfig = Field(default_factory=QualityGatesConfig)
    thresholds: ThresholdsConfig = Field(default_factory=ThresholdsConfig)
    scoring_weights: ScoringWeightsConfig = Field(default_factory=ScoringWeightsConfig)
    penalties: PenaltiesConfig = Field(default_factory=PenaltiesConfig)
    preferred_sources: list[str] = Field(default_factory=list)
    strategic_corridors_and_topics: list[CorridorTopicRule] = Field(default_factory=list)
    sector_visual_queries: dict[str, list[str]] = Field(default_factory=dict)
    actor_aliases_en: dict[str, str] = Field(default_factory=dict)
    region_fallback_terms: dict[str, list[str]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_licenses_and_providers(self) -> "ImageAffinityConfig":
        if not self.enabled_providers:
            raise ValueError("enabled_providers debe contener al menos un proveedor.")
        if not self.allowed_licenses:
            raise ValueError("allowed_licenses no puede estar vacío.")
        disallowed = [lic for lic in self.allowed_licenses if lic not in ALLOWED_IMAGE_LICENSE_SET]
        if disallowed:
            raise ValueError(
                f"allowed_licenses contiene licencias fuera de la lista blanca del proyecto: {disallowed}."
            )
        return self


class EventAffinityProfile(BaseModel):
    """Perfil de búsqueda y señales de afinidad extraído de un evento o consulta."""

    slug: str = ""
    headline: str = ""
    primary_region: str = ""
    geography_terms: list[str] = Field(default_factory=list)
    theme_terms: list[str] = Field(default_factory=list)
    actor_terms: list[str] = Field(default_factory=list)
    matched_rule_ids: list[str] = Field(default_factory=list)
    queries: list[str] = Field(default_factory=list)


class ImageCandidate(BaseModel):
    """Candidato bruto devuelto por un proveedor CC0 / Dominio Público."""

    provider: ProviderName
    title: str
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    image_url: str
    origin_url: str
    source: str
    license: str
    width: int = 0
    height: int = 0
    mime: str = ""


class ScoredCandidate(BaseModel):
    """Resultado de evaluar un ImageCandidate contra EventAffinityProfile e ImageAffinityConfig."""

    candidate: ImageCandidate
    accepted: bool
    rejection_reason: str | None = None
    score: float = 0.0
    meets_suggest_threshold: bool = False
    meets_auto_select_threshold: bool = False
    breakdown: dict[str, float] = Field(default_factory=dict)
    matched_terms: dict[str, list[str]] = Field(default_factory=dict)


def fold_text(text: str | None) -> str:
    """Normaliza texto a minúsculas ASCII sin tildes para coincidencias deterministas ES/EN."""
    raw = html.unescape(str(text or ""))
    raw = _HTML_TAG_RE.sub(" ", raw)
    decomposed = unicodedata.normalize("NFKD", raw)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_only.lower()).strip()


def _contains_phrase(folded_haystack: str, raw_phrase: str) -> bool:
    phrase = fold_text(raw_phrase)
    if not phrase or not folded_haystack:
        return False
    pattern = rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])"
    return bool(re.search(pattern, folded_haystack))


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        cleaned = re.sub(r"\s+", " ", str(item or "")).strip()
        key = fold_text(cleaned)
        if not cleaned or not key or key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
    return result


def load_affinity_config(config_path: Path = DEFAULT_AFFINITY_CONFIG_PATH) -> ImageAffinityConfig:
    """Carga y valida `config/image_affinity.json`."""
    raw = json.loads(Path(config_path).read_text(encoding="utf-8"))
    return ImageAffinityConfig.model_validate(raw)


def _load_taxonomy(taxonomy_path: Path = DEFAULT_TAXONOMY_PATH) -> dict[str, Any]:
    if not taxonomy_path.is_file():
        return {}
    try:
        return json.loads(taxonomy_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _english_alias_for_country(
    country_entry: dict[str, Any],
    actor_aliases_en: dict[str, str],
) -> str:
    name = str(country_entry.get("name") or "").strip()
    folded_name = fold_text(name)
    if folded_name in actor_aliases_en:
        return actor_aliases_en[folded_name]
    aliases = [str(a).strip() for a in (country_entry.get("aliases") or []) if str(a).strip()]
    for alias in aliases:
        if fold_text(alias) in actor_aliases_en:
            return actor_aliases_en[fold_text(alias)]
    # En taxonomy.json suele venir el nombre en inglés como alias (ej. "united states", "germany", "brazil")
    if len(aliases) >= 2:
        second = aliases[1]
        if second.isascii() and len(second) >= 4 and second != folded_name:
            return second.title()
    return name


def _extract_event_dict(event: Any) -> dict[str, Any]:
    if isinstance(event, dict):
        return event
    if hasattr(event, "model_dump"):
        return event.model_dump(mode="python")
    raise TypeError(f"Tipo de evento no soportado para perfilado de afinidad: {type(event)!r}")


def build_event_affinity_profile(
    event: Any,
    *,
    config: ImageAffinityConfig | None = None,
    taxonomy: dict[str, Any] | None = None,
) -> EventAffinityProfile:
    """Extrae señales geográficas, temáticas, de actores y consultas optimizadas para un evento."""
    cfg = config or load_affinity_config()
    tax = taxonomy if taxonomy is not None else _load_taxonomy()
    ev = _extract_event_dict(event)

    slug = str(ev.get("slug") or "")
    headline = str(ev.get("headline") or ev.get("title") or "")
    summary = str(ev.get("event_summary") or ev.get("excerpt") or "")
    informative = str(ev.get("informative_summary") or "")
    primary_region = str(ev.get("primary_region") or ev.get("region") or "")
    sectors = [str(s) for s in (ev.get("strategic_sectors") or ev.get("categoria_geopolitica") or []) if s]
    tags = [str(t) for t in (ev.get("tags") or []) if t]
    actors = [str(a) for a in (ev.get("actor_names") or ev.get("actores_clave") or []) if a]
    countries = [str(c) for c in (ev.get("countries") or []) if c]
    strat_geo = ev.get("strategic_geography") or {}
    locations = [str(loc) for loc in (strat_geo.get("ubicaciones") or []) if loc] if isinstance(strat_geo, dict) else []

    combined_text = " ".join([headline, summary, informative, *sectors, *tags, *actors, *locations])
    folded_all = fold_text(combined_text)

    # 1. Reglas de corredores estratégicos y temas geopolíticos clave
    matched_rules: list[CorridorTopicRule] = []
    geo_terms: list[str] = []
    theme_terms: list[str] = []
    actor_terms: list[str] = []
    queries: list[str] = []

    for rule in cfg.strategic_corridors_and_topics:
        if any(_contains_phrase(folded_all, trig) for trig in rule.triggers):
            matched_rules.append(rule)
            geo_terms.extend(rule.geography_tags)
            theme_terms.extend(rule.theme_tags)

    # 2. Países / geografía detectados contra taxonomy.json + ubicaciones explícitas
    detected_countries_en: list[str] = []
    countries_by_region = tax.get("countries_by_region") if isinstance(tax, dict) else None
    if isinstance(countries_by_region, dict):
        for entries in countries_by_region.values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                c_name = str(entry.get("name") or "")
                aliases = [c_name, *(str(a) for a in (entry.get("aliases") or []))]
                if any(_contains_phrase(folded_all, alias) for alias in aliases if alias):
                    en_name = _english_alias_for_country(entry, cfg.actor_aliases_en)
                    detected_countries_en.append(en_name)
                    geo_terms.append(en_name)
                    if fold_text(c_name) != fold_text(en_name):
                        geo_terms.append(c_name)

    for loc in locations:
        mapped = cfg.actor_aliases_en.get(fold_text(loc), loc)
        geo_terms.append(mapped)
        if mapped != loc:
            geo_terms.append(loc)

    for code_or_country in countries:
        mapped = cfg.actor_aliases_en.get(fold_text(code_or_country), code_or_country)
        if len(mapped) > 2:
            geo_terms.append(mapped)

    # 3. Actores clave mapeados a inglés cuando exista alias
    for actor in actors:
        mapped = cfg.actor_aliases_en.get(fold_text(actor), actor)
        actor_terms.append(mapped)
        if fold_text(actor) != fold_text(mapped):
            actor_terms.append(actor)

    for alias_es, alias_en in cfg.actor_aliases_en.items():
        if _contains_phrase(folded_all, alias_es):
            if alias_en not in detected_countries_en:
                actor_terms.append(alias_en)

    # 4. Sectores estratégicos -> términos visuales en inglés
    sector_queries: list[str] = []
    for sector in sectors:
        visuals = cfg.sector_visual_queries.get(sector)
        if not visuals:
            # Coincidencia flexible por prefijo / texto normalizado
            folded_sec = fold_text(sector)
            for k, vals in cfg.sector_visual_queries.items():
                if folded_sec in fold_text(k) or fold_text(k) in folded_sec:
                    visuals = vals
                    break
        if visuals:
            sector_queries.extend(visuals)
            for v in visuals:
                theme_terms.extend(
                    tok for tok in _WORD_TOKEN_RE.findall(fold_text(v)) if tok not in _STOPWORDS
                )

    for tag in tags:
        mapped_tag = cfg.actor_aliases_en.get(fold_text(tag), tag)
        theme_terms.append(mapped_tag)

    # 5. Fallback regional si no se detectó geografía explícita
    if not geo_terms and primary_region in cfg.region_fallback_terms:
        geo_terms.extend(cfg.region_fallback_terms[primary_region])

    # 6. Construcción de consultas priorizadas (específicas primero, cortas y limpias)
    for rule in matched_rules:
        if rule.visual_queries:
            queries.append(rule.visual_queries[0])

    primary_geo = detected_countries_en[0] if detected_countries_en else (geo_terms[0] if geo_terms else "")
    primary_sector_q = sector_queries[0] if sector_queries else ""

    if primary_geo and primary_sector_q:
        queries.append(f"{primary_geo} {primary_sector_q}")
    elif primary_sector_q:
        queries.append(primary_sector_q)

    # Segunda consulta de corredor si aplica
    for rule in matched_rules:
        if len(rule.visual_queries) > 1:
            queries.append(rule.visual_queries[1])

    # Consulta por actor + geografía o tema
    if actor_terms and primary_geo and fold_text(actor_terms[0]) != fold_text(primary_geo):
        queries.append(f"{actor_terms[0]} {primary_geo}")
    elif primary_geo:
        queries.append(f"{primary_geo} geopolitical infrastructure")

    # Respaldo con términos informativos del titular si aún no hay consultas
    if not queries:
        tokens = [
            tok for tok in _WORD_TOKEN_RE.findall(fold_text(headline)) if tok not in _STOPWORDS
        ][:5]
        if tokens:
            queries.append(" ".join(tokens))
        elif primary_region in cfg.region_fallback_terms:
            queries.append(cfg.region_fallback_terms[primary_region][0])

    deduped_queries = _dedupe_preserve_order(queries)[: cfg.quality_gates.max_queries_per_event]

    return EventAffinityProfile(
        slug=slug,
        headline=headline,
        primary_region=primary_region,
        geography_terms=_dedupe_preserve_order(geo_terms),
        theme_terms=_dedupe_preserve_order(theme_terms),
        actor_terms=_dedupe_preserve_order(actor_terms),
        matched_rule_ids=[r.id for r in matched_rules],
        queries=deduped_queries,
    )


def build_query_affinity_profile(
    query: str,
    *,
    config: ImageAffinityConfig | None = None,
    taxonomy: dict[str, Any] | None = None,
) -> EventAffinityProfile:
    """Construye un perfil de afinidad a partir de una búsqueda libre `--search`."""
    cleaned = re.sub(r"\s+", " ", (query or "")).strip()
    if not cleaned:
        raise ValueError("La consulta --search no puede estar vacía.")
    synthetic = {
        "slug": "",
        "headline": cleaned,
        "event_summary": cleaned,
        "primary_region": "global",
    }
    profile = build_event_affinity_profile(synthetic, config=config, taxonomy=taxonomy)
    # Garantizar que la consulta exacta del usuario sea siempre la primera
    merged_queries = _dedupe_preserve_order([cleaned, *profile.queries])
    tokens = [tok for tok in _WORD_TOKEN_RE.findall(fold_text(cleaned)) if tok not in _STOPWORDS]
    theme_terms = _dedupe_preserve_order([*profile.theme_terms, *tokens])
    return profile.model_copy(
        update={
            "theme_terms": theme_terms,
            "queries": merged_queries[: (config or load_affinity_config()).quality_gates.max_queries_per_event],
        }
    )


def map_external_license(license_name: str | None, license_url: str | None = None) -> str | None:
    """Mapea licencias externas estrictamente a la lista blanca CC0 / Dominio Público o devuelve None."""
    name = fold_text(license_name)
    url = fold_text(license_url)

    # CC0
    if (
        name in {"cc0", "cc0 1.0", "cc-0", "cc-zero", "cc0-1.0"}
        or name.startswith("cc0 ")
        or "creativecommons.org/publicdomain/zero" in url
    ):
        return "CC0"

    # PD-USGov (NASA, DVIDS, NOAA, USGS, DoD, US Navy/Air Force/Army)
    if (
        name.startswith("pd-usgov")
        or name in {"pd-nasa", "pd-us-gov", "usgov", "pd-usgov-nasa", "pd-usgov-dod"}
        or "pd-usgov" in name
    ):
        return "PD-USGov"

    # Public Domain genérico (excluyendo licencias con atribución o restricciones)
    if (
        name in {
            "pdm",
            "public domain",
            "pd",
            "pd-old",
            "pd-old-100",
            "pd-old-70",
            "pd-self",
            "pd-author",
            "pd-ineligible",
            "pd-expired",
            "pd-us",
            "pd-us-expired",
            "no restrictions",
            "public domain mark",
        }
        or name.startswith("pd-old")
        or name.startswith("pd-self")
        or name.startswith("pd-us")
        or "creativecommons.org/publicdomain/mark" in url
    ):
        return "Public Domain"

    return None


def _infer_wikimedia_source(extmetadata: dict[str, Any], title: str) -> str:
    combined = fold_text(
        " ".join([
            title,
            str((extmetadata.get("Credit") or {}).get("value") or ""),
            str((extmetadata.get("Artist") or {}).get("value") or ""),
            str((extmetadata.get("ImageDescription") or {}).get("value") or ""),
            str((extmetadata.get("LicenseShortName") or {}).get("value") or ""),
        ])
    )
    if "earth observatory" in combined:
        return "NASA Earth Observatory"
    if "nasa" in combined:
        return "NASA"
    if "dvids" in combined or "defense visual information" in combined or "u.s. navy" in combined or "u.s. air force" in combined:
        return "DVIDS"
    if "noaa" in combined:
        return "NOAA"
    if "usgs" in combined:
        return "USGS"
    return "Wikimedia Commons"


def _fetch_json(url: str, *, opener=None, timeout: int = 15) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "EjeGlobalImageSearch/1.0 (+https://geopolitycs.com/)",
            "Accept": "application/json",
        },
        method="GET",
    )
    fetch = opener or urllib.request.urlopen
    with fetch(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def search_wikimedia_commons(
    query: str,
    *,
    limit: int = 12,
    opener=None,
    timeout: int = 15,
) -> list[ImageCandidate]:
    """Consulta la API pública de Wikimedia Commons y filtra estrictamente a CC0 / Dominio Público."""
    params = urllib.parse.urlencode({
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrnamespace": "6",
        "gsrsearch": query,
        "gsrlimit": str(max(1, min(limit, 50))),
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
    })
    url = f"https://commons.wikimedia.org/w/api.php?{params}"
    payload = _fetch_json(url, opener=opener, timeout=timeout)
    pages = (payload.get("query") or {}).get("pages") or {}
    if not isinstance(pages, dict):
        return []

    candidates: list[ImageCandidate] = []
    for page in pages.values():
        if not isinstance(page, dict):
            continue
        infos = page.get("imageinfo") or []
        if not infos or not isinstance(infos[0], dict):
            continue
        info = infos[0]
        ext = info.get("extmetadata") if isinstance(info.get("extmetadata"), dict) else {}
        lic_short = str((ext.get("LicenseShortName") or {}).get("value") or "")
        lic_url = str((ext.get("LicenseUrl") or {}).get("value") or "")
        canonical_lic = map_external_license(lic_short, lic_url)
        if canonical_lic is None:
            continue

        img_url = str(info.get("url") or "").strip()
        desc_url = str(info.get("descriptionurl") or img_url).strip()
        if not is_valid_http_url(img_url) or not is_valid_http_url(desc_url):
            continue

        raw_title = str(page.get("title") or "").removeprefix("File:").strip()
        raw_desc = str((ext.get("ImageDescription") or {}).get("value") or "")
        clean_desc = re.sub(r"\s+", " ", _HTML_TAG_RE.sub(" ", html.unescape(raw_desc))).strip()
        raw_cats = str((ext.get("Categories") or {}).get("value") or "")
        tags = [c.strip() for c in raw_cats.split("|") if c.strip()][:20]

        candidates.append(
            ImageCandidate(
                provider="wikimedia",
                title=raw_title,
                description=clean_desc[:400],
                tags=tags,
                image_url=img_url,
                origin_url=desc_url,
                source=_infer_wikimedia_source(ext, raw_title),
                license=canonical_lic,
                width=int(info.get("width") or 0),
                height=int(info.get("height") or 0),
                mime=str(info.get("mime") or ""),
            )
        )
    return candidates


def _infer_openverse_source(item: dict[str, Any]) -> str:
    raw = fold_text(str(item.get("source") or item.get("provider") or ""))
    mapping = {
        "nasa": "NASA",
        "wikimedia": "Wikimedia Commons",
        "spacex": "SpaceX (CC0)",
        "flickr": "Openverse (Flickr CC0)",
        "rawpixel": "Openverse (Rawpixel)",
        "stocksnap": "Openverse (StockSnap)",
    }
    for key, label in mapping.items():
        if key in raw:
            return label
    return "Openverse"


def search_openverse(
    query: str,
    *,
    limit: int = 12,
    opener=None,
    timeout: int = 15,
) -> list[ImageCandidate]:
    """Consulta la API pública de Openverse filtrada exclusivamente a `cc0,pdm`."""
    params = urllib.parse.urlencode({
        "q": query,
        "license": "cc0,pdm",
        "page_size": str(max(1, min(limit, 50))),
    })
    url = f"https://api.openverse.org/v1/images/?{params}"
    payload = _fetch_json(url, opener=opener, timeout=timeout)
    results = payload.get("results") or []
    if not isinstance(results, list):
        return []

    candidates: list[ImageCandidate] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        canonical_lic = map_external_license(
            str(item.get("license") or ""),
            str(item.get("license_url") or ""),
        )
        if canonical_lic is None:
            continue
        img_url = str(item.get("url") or "").strip()
        origin_url = str(item.get("foreign_landing_url") or item.get("detail_url") or img_url).strip()
        if not is_valid_http_url(img_url) or not is_valid_http_url(origin_url):
            continue

        raw_tags = item.get("tags") or []
        tags = [
            str(t.get("name") if isinstance(t, dict) else t).strip()
            for t in raw_tags
            if (t.get("name") if isinstance(t, dict) else t)
        ][:20]

        candidates.append(
            ImageCandidate(
                provider="openverse",
                title=str(item.get("title") or "").strip() or "Imagen sin título",
                description=str(item.get("creator") or "").strip(),
                tags=tags,
                image_url=img_url,
                origin_url=origin_url,
                source=_infer_openverse_source(item),
                license=canonical_lic,
                width=int(item.get("width") or 0),
                height=int(item.get("height") or 0),
                mime=str(item.get("filetype") or ""),
            )
        )
    return candidates


def _url_extension(url: str) -> str:
    path = urllib.parse.urlparse(url).path.lower()
    for ext in (".svg", ".gif", ".ico", ".bmp", ".tif", ".tiff", ".pdf", ".webp", ".jpg", ".jpeg", ".png"):
        if path.endswith(ext):
            return ext
    return ""


def _saturating_match_score(terms: list[str], folded_text: str) -> tuple[float, list[str]]:
    if not terms:
        return 0.0, []
    matched = [term for term in terms if _contains_phrase(folded_text, term)]
    if not matched:
        return 0.0, []
    if len(matched) == 1:
        return 0.65, matched
    if len(matched) == 2:
        return 0.88, matched
    return 1.0, matched


def score_candidate(
    candidate: ImageCandidate,
    profile: EventAffinityProfile,
    config: ImageAffinityConfig,
    *,
    min_suggest_override: float | None = None,
    min_auto_override: float | None = None,
) -> ScoredCandidate:
    """Aplica compuertas de calidad/licencia y calcula el puntaje ponderado de afinidad [0..1]."""
    gates = config.quality_gates
    penalties = config.penalties
    weights = config.scoring_weights
    min_suggest = min_suggest_override if min_suggest_override is not None else config.thresholds.min_suggest_score
    min_auto = min_auto_override if min_auto_override is not None else config.thresholds.min_auto_select_score

    # 1. Compuerta de licencia estricta
    if candidate.license not in set(config.allowed_licenses):
        return ScoredCandidate(
            candidate=candidate,
            accepted=False,
            rejection_reason=f"licencia_no_permitida:{candidate.license}",
        )

    # 2. Compuerta de extensión/formato bloqueado
    ext = _url_extension(candidate.image_url)
    blocked_exts = {e.lower() for e in gates.blocked_extensions}
    if ext in blocked_exts or "svg" in candidate.mime.lower() or "gif" in candidate.mime.lower():
        return ScoredCandidate(
            candidate=candidate,
            accepted=False,
            rejection_reason=f"formato_bloqueado:{ext or candidate.mime}",
        )

    # 3. Compuerta de resolución y relación de aspecto editorial
    if candidate.width < gates.min_width or candidate.height < gates.min_height:
        return ScoredCandidate(
            candidate=candidate,
            accepted=False,
            rejection_reason=f"resolucion_insuficiente:{candidate.width}x{candidate.height}",
        )
    aspect = candidate.width / candidate.height
    if aspect < gates.min_aspect_ratio or aspect > gates.max_aspect_ratio:
        return ScoredCandidate(
            candidate=candidate,
            accepted=False,
            rejection_reason=f"relacion_aspecto_invalida:{aspect:.2f}",
        )

    # 4. Compuerta de términos excluidos (banderas, escudos, logos, capturas, etc.)
    searchable = fold_text(
        " ".join([
            candidate.title,
            candidate.description,
            candidate.source,
            " ".join(candidate.tags),
        ])
    )
    for hard_term in penalties.hard_exclude_terms:
        if fold_text(hard_term) and fold_text(hard_term) in searchable:
            return ScoredCandidate(
                candidate=candidate,
                accepted=False,
                rejection_reason=f"termino_excluido:{hard_term}",
            )

    # 5. Cálculo ponderado de afinidad
    geo_score, geo_hits = _saturating_match_score(profile.geography_terms, searchable)
    theme_score, theme_hits = _saturating_match_score(profile.theme_terms, searchable)
    actor_score, actor_hits = _saturating_match_score(profile.actor_terms, searchable)

    preferred_hit = any(
        fold_text(pref) in searchable for pref in config.preferred_sources if pref.strip()
    )
    source_score = 1.0 if preferred_hit else 0.35

    res_component = 0.5 if candidate.width >= 1200 else 0.5 * (candidate.width / 1200.0)
    ideal_aspect = 16.0 / 9.0
    aspect_delta = abs(aspect - ideal_aspect)
    aspect_component = max(0.0, 0.5 * (1.0 - min(aspect_delta / 1.0, 1.0)))
    tech_score = min(1.0, res_component + aspect_component)

    # Si el evento no declara actores o geografía, redistribuir peso entre las dimensiones activas
    w_geo = weights.geography if profile.geography_terms else 0.0
    w_theme = weights.theme if profile.theme_terms else 0.0
    w_actors = weights.actors if profile.actor_terms else 0.0
    w_src = weights.source_priority
    w_tech = weights.technical_quality
    w_total = w_geo + w_theme + w_actors + w_src + w_tech
    if w_total <= 0:
        w_total = 1.0

    raw_weighted = (
        (w_geo * geo_score)
        + (w_theme * theme_score)
        + (w_actors * actor_score)
        + (w_src * source_score)
        + (w_tech * tech_score)
    ) / w_total

    soft_hits = [
        term for term in penalties.soft_penalty_terms if fold_text(term) and fold_text(term) in searchable
    ]
    penalty = min(penalties.max_soft_penalty, len(soft_hits) * penalties.soft_term_penalty)
    final_score = round(max(0.0, min(1.0, raw_weighted - penalty)), 4)

    return ScoredCandidate(
        candidate=candidate,
        accepted=True,
        score=final_score,
        meets_suggest_threshold=(final_score >= min_suggest),
        meets_auto_select_threshold=(final_score >= min_auto),
        breakdown={
            "geography": round(geo_score, 4),
            "theme": round(theme_score, 4),
            "actors": round(actor_score, 4),
            "source_priority": round(source_score, 4),
            "technical_quality": round(tech_score, 4),
            "penalty": round(penalty, 4),
        },
        matched_terms={
            "geography": geo_hits,
            "theme": theme_hits,
            "actors": actor_hits,
            "soft_penalties": soft_hits,
        },
    )


def _run_provider_searches(
    profile: EventAffinityProfile,
    *,
    config: ImageAffinityConfig,
    providers: list[ProviderName] | None = None,
    opener=None,
    timeout: int = 15,
) -> tuple[list[ImageCandidate], list[str]]:
    active_providers = providers if providers is not None else list(config.enabled_providers)
    limit = config.quality_gates.max_candidates_per_provider
    deduped: list[ImageCandidate] = []
    seen_urls: set[str] = set()
    warnings: list[str] = []

    for query in profile.queries:
        for provider in active_providers:
            try:
                if provider == "wikimedia":
                    batch = search_wikimedia_commons(query, limit=limit, opener=opener, timeout=timeout)
                elif provider == "openverse":
                    batch = search_openverse(query, limit=limit, opener=opener, timeout=timeout)
                else:
                    continue
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                warnings.append(f"{provider} ('{query}'): {exc}")
                continue

            for cand in batch:
                key = cand.image_url.strip().lower()
                if key in seen_urls:
                    continue
                seen_urls.add(key)
                deduped.append(cand)

    return deduped, warnings


def suggest_images_for_profile(
    profile: EventAffinityProfile,
    *,
    config: ImageAffinityConfig | None = None,
    providers: list[ProviderName] | None = None,
    top_k: int | None = None,
    min_score: float | None = None,
    min_auto_score: float | None = None,
    opener=None,
    timeout: int = 15,
) -> dict[str, Any]:
    """Busca, filtra y ordena candidatos CC0/PD por afinidad para un EventAffinityProfile."""
    cfg = config or load_affinity_config()
    raw_candidates, warnings = _run_provider_searches(
        profile,
        config=cfg,
        providers=providers,
        opener=opener,
        timeout=timeout,
    )

    scored_all = [
        score_candidate(
            cand,
            profile,
            cfg,
            min_suggest_override=min_score,
            min_auto_override=min_auto_score,
        )
        for cand in raw_candidates
    ]

    rejected = [item for item in scored_all if not item.accepted]
    eligible = [item for item in scored_all if item.accepted and item.meets_suggest_threshold]

    provider_rank = {name: idx for idx, name in enumerate(cfg.enabled_providers)}
    eligible.sort(
        key=lambda s: (
            s.score,
            s.candidate.width * s.candidate.height,
            -provider_rank.get(s.candidate.provider, 99),
        ),
        reverse=True,
    )

    limit_k = top_k if top_k is not None else cfg.quality_gates.top_k
    top_candidates = eligible[:limit_k]
    best_auto = (
        top_candidates[0]
        if top_candidates and top_candidates[0].meets_auto_select_threshold
        else None
    )

    return {
        "profile": profile.model_dump(mode="json"),
        "candidates": [c.model_dump(mode="json") for c in top_candidates],
        "best_auto_candidate": best_auto.model_dump(mode="json") if best_auto else None,
        "total_fetched": len(raw_candidates),
        "rejected_count": len(rejected),
        "below_threshold_count": len([s for s in scored_all if s.accepted and not s.meets_suggest_threshold]),
        "warnings": warnings,
    }


def suggest_images_for_event(
    event: Any,
    *,
    config: ImageAffinityConfig | None = None,
    taxonomy: dict[str, Any] | None = None,
    providers: list[ProviderName] | None = None,
    top_k: int | None = None,
    min_score: float | None = None,
    min_auto_score: float | None = None,
    opener=None,
    timeout: int = 15,
) -> dict[str, Any]:
    """Extrae el perfil de afinidad de un evento y busca candidatos CC0/PD ordenados."""
    cfg = config or load_affinity_config()
    profile = build_event_affinity_profile(event, config=cfg, taxonomy=taxonomy)
    return suggest_images_for_profile(
        profile,
        config=cfg,
        providers=providers,
        top_k=top_k,
        min_score=min_score,
        min_auto_score=min_auto_score,
        opener=opener,
        timeout=timeout,
    )


def search_images_for_query(
    query: str,
    *,
    config: ImageAffinityConfig | None = None,
    taxonomy: dict[str, Any] | None = None,
    providers: list[ProviderName] | None = None,
    top_k: int | None = None,
    min_score: float | None = None,
    min_auto_score: float | None = None,
    opener=None,
    timeout: int = 15,
) -> dict[str, Any]:
    """Ejecuta búsqueda parametrizada CC0/PD a partir de una consulta libre."""
    cfg = config or load_affinity_config()
    profile = build_query_affinity_profile(query, config=cfg, taxonomy=taxonomy)
    return suggest_images_for_profile(
        profile,
        config=cfg,
        providers=providers,
        top_k=top_k,
        min_score=min_score,
        min_auto_score=min_auto_score,
        opener=opener,
        timeout=timeout,
    )
