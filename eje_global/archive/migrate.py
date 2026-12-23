"""Migrador sin pérdida desde data/articles.json hacia archive/ (JSON particionado)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from eje_global import ARCHIVE_DIR, ROOT, SITE_URL
from eje_global.archive.store import ArchiveStore
from eje_global.schemas.models import (
    Dossier,
    EventImage,
    EventRecord,
    EventSource,
    SourceDocument,
    StrategicInfrastructure,
)

LEGACY_CHOKEPOINTS = [
    StrategicInfrastructure(
        infrastructure_id="infra_malaca",
        slug="estrecho-de-malaca",
        name="Estrecho de Malaca",
        code="NODO 01 · SUDESTE ASIÁTICO",
        category="estrecho_maritimo",
        region="indo-pacifico",
        summary="Paso de ~800 km entre la península Malaya y Sumatra. Es la vía marítima más corta entre el océano Índico y el Pacífico.",
        strategic_importance="Cuello de botella crítico para el abastecimiento energético y manufacturero de Asia Oriental.",
        flows_and_resources="~30% del comercio marítimo global y >20M barriles/día",
        risks_and_uncertainties="Congestión extrema, piratería y tensiones navales en Asia Oriental",
        key_actors=["Singapur", "Malasia", "Indonesia", "China", "Estados Unidos", "Japón", "India"],
        geojson={"type": "Point", "coordinates": [101.2, 2.5]},
    ),
    StrategicInfrastructure(
        infrastructure_id="infra_ormuz",
        slug="estrecho-de-ormuz",
        name="Estrecho de Ormuz",
        code="NODO 02 · GOLFO PÉRSICO",
        category="estrecho_maritimo",
        region="oriente-medio",
        summary="Conecta el golfo Pérsico con el golfo de Omán. En su punto más estrecho mide apenas unos 39 kilómetros.",
        strategic_importance="Principal arteria mundial de exportación marítima de petróleo crudo y gas natural licuado.",
        flows_and_resources="~20% del petróleo mundial y gran parte del GNL catarí",
        risks_and_uncertainties="Cierres parciales, minas navales y escaladas regionales",
        key_actors=["Irán", "Omán", "Arabia Saudita", "Emiratos Árabes Unidos", "Catar"],
        geojson={"type": "Point", "coordinates": [56.25, 26.56]},
    ),
    StrategicInfrastructure(
        infrastructure_id="infra_suez",
        slug="canal-de-suez",
        name="Canal de Suez y Bab el-Mandeb",
        code="NODO 03 · EGIPTO / MAR ROJO",
        category="canal",
        region="oriente-medio",
        summary="Eje marítimo que une el Mediterráneo con el océano Índico, evitando rodear África por el Cabo de Buena Esperanza.",
        strategic_importance="Ruta directa Europa–Asia clave para el tráfico de contenedores, energía y cereales.",
        flows_and_resources="~12% del comercio mundial y ~30% del tráfico de contenedores",
        risks_and_uncertainties="Inseguridad en el Mar Rojo y desvíos de +10 a 14 días",
        key_actors=["Egipto", "Yemen", "Arabia Saudita", "Unión Europea"],
        geojson={"type": "Point", "coordinates": [32.34, 30.58]},
    ),
    StrategicInfrastructure(
        infrastructure_id="infra_panama",
        slug="canal-de-panama",
        name="Canal de Panamá",
        code="NODO 04 · CENTROAMÉRICA",
        category="canal",
        region="america-latina",
        summary="Vía interoceánica de 82 km que conecta el Atlántico con el Pacífico mediante esclusas alimentadas por agua dulce.",
        strategic_importance="Puente estratégico entre las costas de América y las cadenas comerciales del Pacífico.",
        flows_and_resources="~5% del comercio marítimo global",
        risks_and_uncertainties="Sequías asociadas a El Niño que reducen el calado disponible",
        key_actors=["Panamá", "Estados Unidos", "China"],
        geojson={"type": "Point", "coordinates": [-79.68, 9.08]},
    ),
]


def _source_id_for(url: str, medio: str, index: int) -> str:
    seed = url.strip() or f"no-url:{medio}:{index}"
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    return f"src_{digest}"


def _map_source_tier(legacy_tipo: str | None) -> str:
    mapping = {
        "comunicado-oficial": "primaria_oficial",
        "agencia": "agencia_cable",
        "cable": "agencia_cable",
        "medio-primario": "primaria_documento",
        "medio-secundario": "secundaria_medio",
        "otro": "otro",
    }
    return mapping.get(legacy_tipo or "", "secundaria_medio")


def convert_legacy_article(raw: dict) -> EventRecord:
    """Convierte un registro de data/articles.json a EventRecord sin perder ni inventar datos."""
    slug = raw["slug"]
    schema_version = raw.get("editorial_schema_version")
    if schema_version not in (1, 2):
        schema_version = 0

    event_id = str(raw.get("id") or uuid5(NAMESPACE_URL, f"{SITE_URL}/articulos/{slug}"))

    sources: list[SourceDocument] = []
    event_sources: list[EventSource] = []

    raw_sources = raw.get("sources")
    if isinstance(raw_sources, list) and raw_sources:
        for idx, src in enumerate(raw_sources):
            if not isinstance(src, dict):
                continue
            url = str(src.get("url") or "").strip()
            medio = str(src.get("medio") or src.get("name") or "Medio no identificado")
            src_id = _source_id_for(url, medio, idx)
            legacy_tipo = src.get("tipo")
            doc = SourceDocument(
                source_id=src_id,
                url=url,
                publisher_id=str(src.get("id_publicador") or ""),
                publisher_name=medio,
                source_country=src.get("pais_fuente"),
                source_region=src.get("region_fuente"),
                source_tier=_map_source_tier(legacy_tipo),
                legacy_tipo=legacy_tipo,
                shared_agency=str(src.get("agenciaCompartida") or ""),
                origin_key=str(src.get("origen_informativo") or ""),
                original_title=str(src.get("titular") or src.get("title") or ""),
                published_at=src.get("fecha_publicacion"),
                independent=src.get("independiente") is True,
                independence_verified=src.get("independenciaVerificada") is True,
            )
            sources.append(doc)
            event_sources.append(
                EventSource(
                    source_id=src_id,
                    role="fuente_primaria" if doc.source_tier == "primaria_oficial" else "referencia",
                    independent_verified_by_human=doc.independence_verified,
                )
            )

    if not any(s.url for s in sources) and raw.get("source_url"):
        url = str(raw["source_url"]).strip()
        medio = str(raw.get("source_name") or "Medio no identificado")
        src_id = _source_id_for(url, medio, 0)
        sources.append(
            SourceDocument(
                source_id=src_id,
                url=url,
                publisher_name=medio,
                source_tier="secundaria_medio",
                original_title=str(raw.get("title") or ""),
            )
        )
        event_sources.append(EventSource(source_id=src_id, role="referencia"))

    has_verifiable_url = any(bool(s.url) for s in sources)
    raw_corroboration = raw.get("corroboration_status")
    if not has_verifiable_url:
        editorial_status = "legacy_limited"
        corroboration_level = "limitada_legado"
    else:
        editorial_status = "published"
        if raw_corroboration == "independiente":
            corroboration_level = "alta_independiente"
        elif raw_corroboration == "multiples_enlaces_mismo_origen":
            corroboration_level = "mismo_origen_agencia"
        elif raw_corroboration == "independencia_no_verificada":
            corroboration_level = "independencia_no_verificada"
        elif len([s for s in sources if s.url]) == 1:
            corroboration_level = "fuente_unica"
        else:
            corroboration_level = "independencia_no_verificada"

    region_key = raw["region"]
    date_str = raw["date"]
    published_at = raw.get("fecha_publicacion") or f"{date_str}T00:00:00Z"

    from eje_global.ai.language import detect_item_language, should_route_to_global

    original_lang = str(
        raw.get("original_language")
        or detect_item_language(raw["title"], raw.get("excerpt", ""))
    )
    route_to_global = bool(raw.get("route_to_global")) or should_route_to_global(original_lang)

    raw_image = raw.get("image")
    image_record: EventImage | None = None
    if isinstance(raw_image, dict) and raw_image.get("path"):
        image_record = EventImage.model_validate(raw_image)

    return EventRecord(
        event_id=event_id,
        slug=slug,
        schema_version=schema_version,
        editorial_status=editorial_status,
        headline=raw["title"],
        event_summary=raw.get("excerpt", ""),
        informative_summary=raw.get("resumen_neutral") or "",
        original_language=original_lang,
        route_to_global=route_to_global,
        original_headline=raw.get("original_title"),
        original_summary=raw.get("original_excerpt"),
        event_date=date_str,
        captured_at=published_at,
        published_at=published_at,
        updated_at=published_at,
        read_time=raw.get("read_time", "4 min"),
        image=image_record,
        primary_region=region_key,
        region_label=raw.get("region_label") or raw.get("region_principal") or region_key,
        regions=[region_key],
        strategic_sectors=list(raw.get("categoria_geopolitica") or []),
        tags=list(raw.get("categoria_geopolitica") or []),
        source_name=raw.get("source_name", "EJE GLOBAL"),
        corroboration_level=corroboration_level,
        triangulation_level=raw.get("nivel_triangulacion"),
        sources=sources,
        event_sources=event_sources,
        actor_names=list(raw.get("actores_clave") or []),
        is_dossier=bool(raw.get("is_dossier", False)),
        body=list(raw.get("body") or []),
        selection_reason=str(raw.get("selection_reason") or ""),
        coverage_reports=list(raw.get("coverage_reports") or []),
        perspectives=list(raw.get("perspectives") or []),
        legacy_analysis_lenses=raw.get("analysis_lenses"),
        editorial_review_required=bool(raw.get("editorial_review_required", False)),
    )


def migrate_from_articles_json(
    data_file: Path = ROOT / "data" / "articles.json",
    archive_dir: Path = ARCHIVE_DIR,
) -> dict[str, int]:
    """Migra todos los artículos de data/articles.json al archivo particionado archive/."""
    raw_articles = json.loads(data_file.read_text(encoding="utf-8"))
    store = ArchiveStore(archive_dir)
    store.ensure_dirs()

    migrated = 0
    legacy_limited = 0
    dossiers_created = 0

    for raw in raw_articles:
        event = convert_legacy_article(raw)
        store.save_event(event, allow_migration_overwrite=True)
        migrated += 1
        if event.editorial_status == "legacy_limited":
            legacy_limited += 1
        if event.is_dossier:
            dossier = Dossier(
                dossier_id=f"dos_{event.slug}",
                slug=event.slug,
                title=event.headline,
                subtitle=event.event_summary,
                region=event.primary_region,
                framework_summary=event.event_summary,
                status="activo",
                event_ids=[event.event_id],
                updated_at=event.updated_at,
            )
            store.save_dossier(dossier)
            dossiers_created += 1

    for infra in LEGACY_CHOKEPOINTS:
        store.save_infrastructure(infra)

    return {
        "migrated_events": migrated,
        "legacy_limited_events": legacy_limited,
        "dossiers_seeded": dossiers_created,
        "infrastructures_seeded": len(LEGACY_CHOKEPOINTS),
    }


if __name__ == "__main__":
    summary = migrate_from_articles_json()
    print(f"[OK] Migración completada: {summary}")
