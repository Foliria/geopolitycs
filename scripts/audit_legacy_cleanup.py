#!/usr/bin/env python3
"""Limpieza quirúrgica, determinista e inmutable del archivo legado (Fase 3).

Reglas no negociables:
- NUNCA elimina registros de `archive/events/` (solo cambia `editorial_status='archived'`
  y registra un `CorrectionLog` inmutable).
- NUNCA inventa URLs ni atribuciones.
- Idempotente: ejecutarlo varias veces produce el mismo resultado sin duplicar `CorrectionLog`.

Uso:
  python scripts/audit_legacy_cleanup.py                # Modo --dry-run (solo lectura)
  python scripts/audit_legacy_cleanup.py --apply        # Aplica limpieza, sincroniza JSON y compila HTML
  python scripts/audit_legacy_cleanup.py --apply --dist # Además ensambla dist/
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global import ARCHIVE_DIR, BUILD_DIR, CONFIG_DIR
from eje_global.ai.gemini_workspace import prepare_gemini_batch
from eje_global.archive.sqlite_index import SQLiteArchiveIndex
from eje_global.archive.store import ArchiveStore
from eje_global.build.renderer import SiteRenderer
from eje_global.schemas.models import CorrectionLog, EventRecord
from scripts.build_dist import build_dist

DATA_FILE = ROOT / "data" / "articles.json"

ROBOTIC_TAIL_PREFIXES = (
    "Contraste de cobertura:",
    "Relevancia geopolítica:",
)

# 7 artículos no geopolíticos confirmados en la auditoría de los 101 artículos
NON_GEOPOLITICAL_ARCHIVES: dict[str, str] = {
    "2026-12-03-el-monje-budista-que-entreno-a-ratas-superestrella-para-detectar-minas-t": (
        "Fuera de alcance geopolítico (curiosidad/perfil humano sin coyuntura estratégica)."
    ),
    "2026-12-03-como-el-fallecido-magnate-warren-buffett-se-convirtio-en-el-inversor-mas": (
        "Fuera de alcance geopolítico (perfil biográfico/financiero doméstico sin vínculo interestatal)."
    ),
    "2026-12-03-pensamos-que-el-vih-es-una-epidemia-del-pasado-y-por-eso-bajamos-la-guar": (
        "Fuera de alcance geopolítico (nota de salud pública general sin dimensión estratégica)."
    ),
    "2026-12-03-por-que-la-temperatura-corporal-de-los-humanos-se-ha-reducido-en-los-ult": (
        "Fuera de alcance geopolítico (divulgación médica general sin relación con política internacional)."
    ),
    "2026-12-03-por-que-hugh-glass-el-cazador-que-fue-brutalmente-atacado-por-un-oso-e-i": (
        "Fuera de alcance geopolítico (historia/cine del siglo XIX ajena al observatorio)."
    ),
    "2026-12-03-ximena-santaolalla-busca-justicia-contra-su-expadrastro": (
        "Fuera de alcance geopolítico (caso judicial familiar doméstico en México)."
    ),
    "2026-12-03-el-ejercito-de-ee-uu-fija-para-el-sabado-la-ejecucion-de-hasan-quien-pid": (
        "Fuera de alcance geopolítico (justicia militar doméstica interna de EE. UU.)."
    ),
}

# 11 duplicados redundantes de 4 eventos + 1 cascarón v2 vacío (Mercosur) con instrucciones al editor
DUPLICATE_AND_SHELL_ARCHIVES: dict[str, str] = {
    # Consolidación Jensen Huang / Nvidia (se conserva #003 agrupada)
    "2026-12-04-trump-defiende-a-jensen-huang-o-al-activo-estrategico-de-nvidia-para-ee": (
        "Consolidación de evento duplicado (comparecencia Jensen Huang/Nvidia; se conserva ficha principal)."
    ),
    "2026-12-04-del-sexo-con-la-espia-a-las-mentiras-las-diez-claves-del-paso-volcanico": (
        "Consolidación de evento duplicado (comparecencia Jensen Huang/Nvidia; se conserva ficha principal)."
    ),
    "2026-12-03-usted-cree-que-elvis-esta-vivo-el-congreso-abronca-a-huang-y-cuestiona-s": (
        "Consolidación de evento duplicado (comparecencia Jensen Huang/Nvidia; se conserva ficha principal)."
    ),
    "2026-12-03-jensen-huang-reconoce-que-chips-de-nvidia-llegan-de-contrabando-a-china": (
        "Consolidación de evento duplicado (comparecencia Jensen Huang/Nvidia sin cuerpo propio)."
    ),
    "2026-12-03-huang-comparece-ante-el-senado-estadounidense-por-relacion-extramarital": (
        "Consolidación de evento duplicado (comparecencia Jensen Huang/Nvidia; se conserva ficha principal)."
    ),
    "2026-12-03-en-vivo-jensen-huang-comparece-ante-el-senado-de-ee-uu-en-una-audiencia": (
        "Consolidación de evento duplicado (comparecencia Jensen Huang/Nvidia sin cuerpo propio)."
    ),
    "2026-12-03-en-directo-el-ceo-de-nvidia-admite-que-se-contrabandean-chips-sensibles": (
        "Consolidación de evento duplicado (comparecencia Jensen Huang/Nvidia; se conserva ficha principal)."
    ),
    # Consolidación Israel / Eisenkot / Netanyahu (se conserva #022 en español y Oriente Medio)
    "2026-12-04-israels-eisenkot-races-to-form-government-before-sunday-deadline": (
        "Consolidación de duplicado + retirada de cascarón v2 en inglés con instrucciones al editor."
    ),
    "2026-12-03-israel-los-unicos-seis-diputados-de-bennett-lo-abandonan-por-frustrar-un": (
        "Consolidación de evento duplicado (formación de gobierno en Israel; se conserva ficha principal)."
    ),
    # Consolidación Edmundo González / Venezuela (se conserva #016 sin truncamiento)
    "2026-12-04-edmundo-gonzalez-deja-el-exilio-en-espana-y-entra-sin-problemas-en-venez": (
        "Consolidación de evento duplicado (regreso de Edmundo González a Venezuela; se conserva ficha completa)."
    ),
    # Consolidación ataque en Kiev frente a la Embajada alemana (se conserva #051)
    "2026-12-03-johan-wadephul-tras-ataque-frente-a-la-embajada-de-alemania-en-kiev-no-n": (
        "Consolidación de evento duplicado (ataque ruso en Kiev junto a Embajada alemana; se conserva ficha principal)."
    ),
    # Retirada temporal del cascarón v2 vacío de Mercosur (en cola para reescritura v3 con sus 2 fuentes)
    "2026-12-04-mercosur-realiza-en-montevideo-una-cumbre-marcada-por-las-diferencias-en": (
        "Cascarón schema v2 sin redacción propia y con instrucciones al editor; archivado en espera de reescritura v3."
    ),
}

# Correcciones objetivas de región confirmadas en la auditoría
REGION_FIXES: dict[str, tuple[str, str]] = {
    "2026-12-02-brics-cumbre-nueva-delhi-arquitectura-sanitaria-comercio": (
        "global",
        "Cumbre multilateral BRICS con agenda sanitaria y comercial transregional (estaba en Oriente Medio).",
    ),
    "2026-12-02-oms-acuerdo-pandemias-pabs-cooperacion-sanitaria": (
        "global",
        "Acuerdo multilateral de pandemias de la OMS de alcance global (estaba en Oriente Medio).",
    ),
    "2026-12-03-el-pais-cuya-revolucion-solar-ha-sido-tan-exitosa-que-su-red-electrica-s": (
        "indo-pacifico",
        "Nota sobre la transición energética de Pakistán (estaba clasificada en Europa y Eurasia).",
    ),
    "2026-12-03-puede-musk-unir-tesla-y-spacex-en-un-solo-gigante-tecnologico": (
        "norteamerica",
        "Nota sobre corporaciones tecnológicas estadounidenses (estaba clasificada en Europa y Eurasia).",
    ),
    "2026-12-03-china-extiende-hasta-finales-de-2028-la-exencion-de-visado-para-ciudadan": (
        "indo-pacifico",
        "Política exterior y de visados de China para 49 países (estaba clasificada en América Latina).",
    ),
    "2026-12-03-la-nasa-destruira-la-estacion-espacial-internacional-asi-sera-el-final": (
        "global",
        "Gobernanza espacial internacional de la Estación Espacial Internacional (estaba en Indo-Pacífico).",
    ),
    "2026-12-03-macrojuicio-contra-las-maras-en-el-salvador-se-consolida-el-modelo-bukel": (
        "america-latina",
        "Nota sobre El Salvador y el debate regional de seguridad (estaba en Europa y Eurasia).",
    ),
}


def _load_region_labels(config_dir: Path = CONFIG_DIR) -> dict[str, str]:
    taxonomy = json.loads((Path(config_dir) / "taxonomy.json").read_text(encoding="utf-8"))
    return {key: info["label"] for key, info in taxonomy["regions"].items()}


def _strip_robotic_tail(body: list[str]) -> tuple[list[str], int]:
    cleaned = [
        p for p in body
        if not any(p.strip().startswith(prefix) for prefix in ROBOTIC_TAIL_PREFIXES)
    ]
    return cleaned, len(body) - len(cleaned)


def _has_correction_id(event: EventRecord, correction_id: str) -> bool:
    return any(c.correction_id == correction_id for c in event.corrections)


def run_legacy_cleanup(
    *,
    archive_dir: Path = ARCHIVE_DIR,
    data_file: Path = DATA_FILE,
    site_root: Path = ROOT,
    db_path: Path = BUILD_DIR / "observatorio.sqlite",
    apply: bool = False,
    rebuild_site: bool = True,
    export_gemini_dir: Path | None = None,
) -> dict[str, Any]:
    """Ejecuta (o simula en dry-run) el saneamiento inmutable de Fase 3 sobre archive/."""
    store = ArchiveStore(archive_dir)
    events = store.load_all_events()
    region_labels = _load_region_labels()
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    archive_reasons = {**NON_GEOPOLITICAL_ARCHIVES, **DUPLICATE_AND_SHELL_ARCHIVES}

    summary: dict[str, Any] = {
        "mode": "apply" if apply else "dry_run",
        "total_archive_events": len(events),
        "tails_cleaned": [],
        "regions_fixed": [],
        "archived_non_geopolitical": [],
        "archived_duplicates_or_shells": [],
        "already_clean_skipped": 0,
        "public_events_after": 0,
        "archived_events_after": 0,
        "gemini_batch_exported": None,
    }

    updated_events_by_slug: dict[str, EventRecord] = {}
    archived_slugs_all: set[str] = set()

    for event in events:
        changed = False
        new_corrections = list(event.corrections)
        updates: dict[str, Any] = {}

        # 1. Retirar los 2 párrafos robóticos finales en fichas de redacción propia (Grupo 4)
        if event.editorial_status == "legacy_limited":
            cleaned_body, removed_count = _strip_robotic_tail(event.body)
            if removed_count > 0:
                corr_id = f"cor_f3_tail_{event.event_id[:12]}"
                updates["body"] = cleaned_body
                if not _has_correction_id(event, corr_id):
                    new_corrections.append(
                        CorrectionLog(
                            correction_id=corr_id,
                            event_id=event.event_id,
                            date_utc=now_iso,
                            correction_type="editorial",
                            field_changed="body",
                            before_summary=f"{len(event.body)} párrafos (incluye {removed_count} de sistema)",
                            after_summary=f"{len(cleaned_body)} párrafos de redacción propia limpios",
                            reason=(
                                "Saneamiento Fase 3: se retiran los párrafos automáticos de cola "
                                "('Contraste de cobertura' y 'Relevancia geopolítica') manteniendo la nota "
                                "de trazabilidad histórica únicamente en la caja de fuentes."
                            ),
                        )
                    )
                summary["tails_cleaned"].append(event.slug)
                changed = True

        # 2. Corregir regiones objetivamente erróneas
        if event.slug in REGION_FIXES:
            target_region, reason = REGION_FIXES[event.slug]
            if event.primary_region != target_region:
                target_label = region_labels[target_region]
                corr_id = f"cor_f3_reg_{event.event_id[:12]}"
                updates["primary_region"] = target_region
                updates["region_label"] = target_label
                updates["regions"] = [target_region]
                if not _has_correction_id(event, corr_id):
                    new_corrections.append(
                        CorrectionLog(
                            correction_id=corr_id,
                            event_id=event.event_id,
                            date_utc=now_iso,
                            correction_type="clasificacion",
                            field_changed="primary_region",
                            before_summary=f"{event.primary_region} ({event.region_label})",
                            after_summary=f"{target_region} ({target_label})",
                            reason=reason,
                        )
                    )
                summary["regions_fixed"].append(
                    {"slug": event.slug, "from": event.primary_region, "to": target_region}
                )
                changed = True

        # 3. Archivar (sin borrar) artículos no geopolíticos, duplicados redundantes y cascarones v2 vacíos
        if event.slug in archive_reasons:
            if event.editorial_status != "archived":
                reason = archive_reasons[event.slug]
                corr_id = f"cor_f3_arch_{event.event_id[:12]}"
                updates["editorial_status"] = "archived"
                if not _has_correction_id(event, corr_id):
                    new_corrections.append(
                        CorrectionLog(
                            correction_id=corr_id,
                            event_id=event.event_id,
                            date_utc=now_iso,
                            correction_type="editorial",
                            field_changed="editorial_status",
                            before_summary=event.editorial_status,
                            after_summary="archived",
                            reason=reason,
                        )
                    )
                if event.slug in NON_GEOPOLITICAL_ARCHIVES:
                    summary["archived_non_geopolitical"].append(event.slug)
                else:
                    summary["archived_duplicates_or_shells"].append(event.slug)
                changed = True

        if changed:
            updates["corrections"] = new_corrections
            updates["updated_at"] = now_iso
            updated_event = event.model_copy(update=updates)
            updated_events_by_slug[event.slug] = updated_event
            if apply:
                store.save_event(updated_event)
            if updated_event.editorial_status == "archived":
                archived_slugs_all.add(updated_event.slug)
        else:
            summary["already_clean_skipped"] += 1
            if event.editorial_status == "archived":
                archived_slugs_all.add(event.slug)

    summary["archived_events_after"] = len(archived_slugs_all)
    summary["public_events_after"] = len(events) - len(archived_slugs_all)

    # 4. Sincronizar data/articles.json con el catálogo público saneado
    if apply and data_file.is_file():
        raw_articles = json.loads(data_file.read_text(encoding="utf-8"))
        synced_articles = []
        for art in raw_articles:
            slug = art.get("slug", "")
            if slug in archived_slugs_all:
                continue
            if slug in updated_events_by_slug:
                ev = updated_events_by_slug[slug]
                art["region"] = ev.primary_region
                art["region_label"] = ev.region_label
                if "region_principal" in art:
                    art["region_principal"] = ev.region_label
                if ev.editorial_status == "legacy_limited":
                    art["body"] = ev.body
            synced_articles.append(art)
        data_file.write_text(
            json.dumps(synced_articles, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        summary["articles_json_public_count"] = len(synced_articles)

    # 5. Recompilar SQLite+FTS5 y regenerar páginas HTML públicas limpias (podando archivadas)
    if apply and rebuild_site:
        sqlite_idx = SQLiteArchiveIndex(db_path)
        summary["sqlite_stats"] = sqlite_idx.rebuild_from_store(store)
        renderer = SiteRenderer(root=site_root)
        summary["render_stats"] = renderer.render_all(
            store,
            rebuild_articles=True,
            prune_archived=True,
        )

    # 6. Exportar lote opcional para reescritura v3 con Gemini sin API
    if export_gemini_dir is not None:
        current_events = store.load_all_events()
        candidate_groups: list[list[dict[str, Any]]] = []
        for ev in current_events:
            is_mercosur_shell = ev.slug == "2026-12-04-mercosur-realiza-en-montevideo-una-cumbre-marcada-por-las-diferencias-en"
            is_rss_upgrade_target = (
                ev.editorial_status != "archived"
                and ev.schema_version in (0, 1, 2)
                and any(s.url for s in ev.sources)
            )
            if not (is_rss_upgrade_target or is_mercosur_shell):
                continue
            group = [
                {
                    "title": s.original_title or ev.headline,
                    "description": s.original_rss_excerpt or ev.event_summary,
                    "url": s.url,
                    "source_name": s.publisher_name,
                    "publisher_id": s.publisher_id,
                    "source_country": s.source_country,
                    "source_region": s.source_region,
                    "language": s.language,
                    "source_tier": s.source_tier,
                    "shared_agency": s.shared_agency,
                    "origin_key": s.origin_key,
                    "published_at": s.published_at,
                }
                for s in ev.sources
                if s.url
            ]
            if group:
                candidate_groups.append(group)
        if candidate_groups:
            batch_path, instr_path = prepare_gemini_batch(
                candidate_groups,
                output_dir=export_gemini_dir,
                archive_dir=archive_dir,
                db_path=db_path,
                today_str="legado-prioritario",
            )
            summary["gemini_batch_exported"] = {
                "batch_path": str(batch_path),
                "instructions_path": str(instr_path),
                "candidates_count": len(candidate_groups),
            }

    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Saneamiento inmutable de Fase 3 sobre el archivo histórico de EJE GLOBAL."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Aplica los cambios en archive/, data/articles.json y recompila el sitio. Sin esta bandera corre en modo --dry-run.",
    )
    parser.add_argument(
        "--dist",
        action="store_true",
        help="Al usar --apply, ensambla además el artefacto limpio en dist/.",
    )
    parser.add_argument(
        "--export-gemini-batch",
        type=Path,
        default=None,
        help="Directorio donde exportar un lote sanitizado de notas RSS vigentes para reescritura v3 con Gemini sin API.",
    )
    args = parser.parse_args()

    result = run_legacy_cleanup(
        apply=args.apply,
        export_gemini_dir=args.export_gemini_batch,
    )

    if args.apply and args.dist:
        dest = build_dist(ROOT)
        result["dist_dir"] = str(dest)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
