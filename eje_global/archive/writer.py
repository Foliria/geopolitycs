"""Escritor inmutable de fuente única de verdad en archive/events/ y proyección a data/articles.json."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eje_global import ARCHIVE_DIR, ROOT
from eje_global.ai.language import should_route_to_global
from eje_global.archive.migrate import convert_legacy_article
from eje_global.archive.store import ArchiveStore
from eje_global.schemas.models import CorrectionLog, Dossier, EventRecord, SourceDocument

logger = logging.getLogger(__name__)


def _corroboration_level_to_legacy(level: str) -> str:
    mapping = {
        "alta_independiente": "independiente",
        "mismo_origen_agencia": "multiples_enlaces_mismo_origen",
        "independencia_no_verificada": "independencia_no_verificada",
        "fuente_unica": "fuente_unica",
        "limitada_legado": "limitada_legado",
    }
    return mapping.get(level, "independencia_no_verificada")


def _source_doc_to_legacy(doc: SourceDocument, schema_version: int) -> dict[str, Any]:
    legacy_tipo = doc.legacy_tipo
    if not legacy_tipo:
        tier_map = {
            "primaria_oficial": "comunicado-oficial",
            "agencia_cable": "agencia",
            "primaria_documento": "medio-primario",
            "secundaria_medio": "medio-secundario",
            "otro": "otro",
        }
        legacy_tipo = tier_map.get(doc.source_tier, "medio-secundario")

    record: dict[str, Any] = {
        "url": doc.url,
        "medio": doc.publisher_name,
        "tipo": legacy_tipo,
        "agenciaCompartida": doc.shared_agency,
        "independiente": bool(doc.independent),
        "independenciaVerificada": bool(doc.independence_verified),
    }
    if doc.original_title:
        record["titular"] = doc.original_title
    if schema_version == 2:
        record.update(
            {
                "pais_fuente": doc.source_country,
                "region_fuente": doc.source_region,
                "id_publicador": doc.publisher_id,
                "fecha_publicacion": doc.published_at,
                "origen_informativo": doc.origin_key,
            }
        )
    return record


def upsert_event_from_article(
    article: dict[str, Any],
    *,
    store: ArchiveStore | None = None,
    archive_dir: Path = ARCHIVE_DIR,
    author: str = "@update_news",
) -> Path | None:
    """Escribe o actualiza un EventRecord en archive/events/YYYY/MM/<event_id>.json.

    Invariantes estrictos:
      1. Nunca sobrescribe ni resucita un evento con editorial_status == 'archived'.
      2. Preserva campos inmutables (event_id, slug, captured_at, analysis_versions, corrections).
      3. Garantiza route_to_global=True cuando original_language != 'es'.
    """
    active_store = store or ArchiveStore(archive_dir)
    active_store.ensure_dirs()

    candidate = convert_legacy_article(article)
    if should_route_to_global(candidate.original_language):
        candidate = candidate.model_copy(update={"route_to_global": True})

    existing = (
        active_store.load_event_by_id(candidate.event_id)
        or active_store.load_event_by_slug(candidate.slug)
    )

    if existing is not None:
        if existing.editorial_status == "archived":
            logger.info(
                "Evento %s (%s) está archivado; se omite para evitar resurrección.",
                existing.event_id,
                existing.slug,
            )
            return None

        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        corrections = list(existing.corrections)
        if existing.primary_region != candidate.primary_region:
            corrections.append(
                CorrectionLog(
                    correction_id=f"cor_reg_{existing.event_id[:12]}_{len(corrections) + 1}",
                    event_id=existing.event_id,
                    date_utc=now_iso,
                    correction_type="clasificacion",
                    field_changed="primary_region",
                    before_summary=existing.primary_region,
                    after_summary=candidate.primary_region,
                    reason="Actualización objetiva de región desde flujo editorial.",
                    author=author,
                )
            )

        merged = candidate.model_copy(
            update={
                "event_id": existing.event_id,
                "slug": existing.slug,
                "captured_at": existing.captured_at,
                "updated_at": now_iso,
                "analysis_versions": existing.analysis_versions,
                "current_analysis_version": existing.current_analysis_version,
                "corrections": corrections,
                "editorial_status": existing.editorial_status,
                "image": candidate.image if candidate.image is not None else existing.image,
                "route_to_global": (
                    candidate.route_to_global
                    or should_route_to_global(candidate.original_language)
                ),
            }
        )
        target = active_store.save_event(merged)
        saved_event = merged
    else:
        target = active_store.save_event(candidate)
        saved_event = candidate

    if saved_event.is_dossier:
        dossier = Dossier(
            dossier_id=f"dos_{saved_event.slug}",
            slug=saved_event.slug,
            title=saved_event.headline,
            subtitle=saved_event.event_summary,
            region=saved_event.primary_region,
            framework_summary=saved_event.event_summary,
            status="activo",
            event_ids=[saved_event.event_id],
            updated_at=saved_event.updated_at,
        )
        active_store.save_dossier(dossier)

    return target


def event_to_legacy_article(
    event: EventRecord,
    existing_raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Proyecta un EventRecord publicado al esquema compatible con data/articles.json y validate_editorial.py."""
    base: dict[str, Any] = dict(existing_raw) if isinstance(existing_raw, dict) else {}

    primary_url = next((s.url for s in event.sources if s.url), "")
    legacy_sources = [
        _source_doc_to_legacy(src, event.schema_version) for src in event.sources
    ]

    projected: dict[str, Any] = {
        **base,
        "slug": event.slug,
        "title": event.headline,
        "excerpt": event.event_summary,
        "region": event.primary_region,
        "region_label": event.region_label or event.primary_region,
        "date": event.event_date,
        "read_time": event.read_time,
        "source_name": event.source_name,
        "source_url": primary_url or base.get("source_url", ""),
        "is_dossier": bool(event.is_dossier),
        "body": list(event.body),
        "sources": legacy_sources if legacy_sources else list(base.get("sources") or []),
        "original_language": event.original_language,
        "route_to_global": bool(
            event.route_to_global or should_route_to_global(event.original_language)
        ),
    }

    if event.image is not None:
        projected["image"] = event.image.model_dump(mode="json", exclude_none=True)
    else:
        projected.pop("image", None)

    if event.original_headline:
        projected["original_title"] = event.original_headline
    if event.original_summary:
        projected["original_excerpt"] = event.original_summary

    if event.schema_version in (1, 2):
        projected["editorial_schema_version"] = event.schema_version
        projected["editorial_review_required"] = bool(event.editorial_review_required)
        projected["selection_reason"] = event.selection_reason or base.get("selection_reason", "")
        projected["corroboration_status"] = base.get(
            "corroboration_status",
            _corroboration_level_to_legacy(event.corroboration_level),
        )
        projected["coverage_reports"] = list(event.coverage_reports)
        projected["perspectives"] = list(event.perspectives)
        if event.legacy_analysis_lenses is not None:
            projected["analysis_lenses"] = dict(event.legacy_analysis_lenses)

    if event.schema_version == 2:
        projected.update(
            {
                "id": event.event_id,
                "fecha_publicacion": event.published_at,
                "categoria_geopolitica": list(event.strategic_sectors or event.tags),
                "region_principal": event.region_label or event.primary_region,
                "actores_clave": list(event.actor_names),
                "nivel_triangulacion": event.triangulation_level or base.get("nivel_triangulacion") or "Bajo",
                "resumen_neutral": event.informative_summary if event.informative_summary else base.get("resumen_neutral"),
            }
        )

    return projected


def rebuild_articles_projection(
    *,
    store: ArchiveStore | None = None,
    archive_dir: Path = ARCHIVE_DIR,
    output_path: Path = ROOT / "data" / "articles.json",
) -> list[dict[str, Any]]:
    """Regenera data/articles.json como proyección derivada exclusivamente desde archive/events/ (excluye archived)."""
    active_store = store or ArchiveStore(archive_dir)
    existing_by_slug: dict[str, dict[str, Any]] = {}
    if output_path.is_file():
        try:
            raw_list = json.loads(output_path.read_text(encoding="utf-8"))
            if isinstance(raw_list, list):
                existing_by_slug = {
                    str(item["slug"]): item
                    for item in raw_list
                    if isinstance(item, dict) and item.get("slug")
                }
        except (OSError, ValueError):
            existing_by_slug = {}

    public_events = active_store.load_public_events()
    projected = [
        event_to_legacy_article(event, existing_raw=existing_by_slug.get(event.slug))
        for event in public_events
    ]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(projected, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return projected
