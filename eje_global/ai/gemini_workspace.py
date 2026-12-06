"""Flujo editorial asistido por Gemini SIN API Key (usando tu suscripción activa).

Paso A (prepare_gemini_batch): sanitiza candidatos externos, consulta antecedentes
en SQLite+FTS5 y escribe un paquete JSON cerrado + instrucciones listas para Gemini.

Paso B (ingest_gemini_output): recibe el JSON generado por Gemini, valida cada
ficha con Pydantic v2 + Etapa 9 (anti-alucinación, firewall epistémico, trazabilidad
de URLs), registra AITrace con costo $0 y persiste de forma inmutable en archive/.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from eje_global import ARCHIVE_DIR, BUILD_DIR, ROOT
from eje_global.ai.language import detect_item_language, should_route_to_global
from eje_global.ai.sanitizer import wrap_untrusted_source
from eje_global.ai.validator_stage9 import validate_v3_event
from eje_global.archive.sqlite_index import SQLiteArchiveIndex
from eje_global.archive.store import ArchiveStore
from eje_global.build.renderer import SiteRenderer
from eje_global.schemas.models import AITrace, EventRecord

PROMPT_FILE = ROOT / "prompts" / "pipeline_gemini_maestro_v2.md"


def prompt_sha256(prompt_path: Path = PROMPT_FILE) -> str:
    content = prompt_path.read_bytes()
    return hashlib.sha256(content).hexdigest()


def _source_id(url: str, publisher: str, index: int) -> str:
    seed = url.strip() or f"{publisher}:{index}"
    return f"src_{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:12]}"


def _infer_prompt_version(prompt_path: Path) -> str:
    stem = prompt_path.stem.lower()
    if "_v" in stem:
        return f"v{stem.rsplit('_v', 1)[1]}"
    return "v2"


def prepare_gemini_batch(
    candidate_groups: list[list[dict]],
    *,
    output_dir: Path = ROOT / "borradores",
    archive_dir: Path = ARCHIVE_DIR,
    db_path: Path = BUILD_DIR / "observatorio.sqlite",
    prompt_path: Path = PROMPT_FILE,
    today_str: str | None = None,
) -> tuple[Path, Path]:
    """Construye un lote sanitizado y trazable para que Gemini realice las Etapas 2–8 sin API."""
    now_utc = datetime.now(timezone.utc)
    date_label = today_str or now_utc.strftime("%Y-%m-%d")
    batch_id = f"batch_{date_label}_{uuid4().hex[:8]}"
    p_hash = prompt_sha256(prompt_path)
    p_version = _infer_prompt_version(prompt_path)

    store = ArchiveStore(archive_dir)
    sqlite_idx = SQLiteArchiveIndex(db_path)
    if store.events_dir.exists():
        sqlite_idx.rebuild_from_store(store)

    candidates_payload: list[dict] = []
    allowed_urls: set[str] = set()
    total_injection_warnings = 0

    for idx, group in enumerate(candidate_groups, start=1):
        if not group:
            continue
        candidate_id = f"cand_{date_label.replace('-', '')}_{idx:03d}"
        sanitized_sources: list[dict] = []
        wrapped_blocks: list[str] = []
        warnings: list[str] = []

        for s_idx, item in enumerate(group):
            url = str(item.get("url") or item.get("link") or "").strip()
            publisher = str(item.get("source_name") or item.get("medio") or "Medio no identificado")
            s_id = _source_id(url, publisher, s_idx)
            san = wrap_untrusted_source(
                source_id=s_id,
                url=url,
                publisher_name=publisher,
                raw_title=str(item.get("title") or ""),
                raw_excerpt=str(item.get("description") or item.get("excerpt") or ""),
            )
            if url:
                allowed_urls.add(url)
            warnings.extend(san.injection_warnings)
            wrapped_blocks.append(san.wrapped_block)
            detected_lang = item.get("language") or detect_item_language(san.clean_title, san.clean_excerpt)
            sanitized_sources.append({
                "source_id": s_id,
                "url": url,
                "publisher_id": str(item.get("publisher_id") or ""),
                "publisher_name": publisher,
                "source_country": item.get("source_country"),
                "source_region": item.get("source_region"),
                "language": detected_lang,
                "source_tier": item.get("source_tier") or "secundaria_medio",
                "shared_agency": str(item.get("agenciaCompartida") or item.get("shared_agency") or ""),
                "origin_key": str(item.get("origen_informativo") or item.get("origin_key") or ""),
                "original_title": san.clean_title,
                "original_rss_excerpt": san.clean_excerpt,
                "published_at": item.get("published_at") if isinstance(item.get("published_at"), str) else None,
                "captured_at": now_utc.isoformat().replace("+00:00", "Z"),
            })

        total_injection_warnings += len(warnings)
        # Búsqueda de antecedentes en archivo histórico (Etapa 5)
        query_seed = " ".join(s["original_title"] for s in sanitized_sources[:2])
        historical_matches = sqlite_idx.search_events(query_seed, limit=4) if db_path.is_file() else []
        candidate_languages = [s["language"] for s in sanitized_sources]
        candidate_lang = "es" if "es" in candidate_languages else (candidate_languages[0] if candidate_languages else "es")

        candidates_payload.append({
            "candidate_id": candidate_id,
            "original_language": candidate_lang,
            "route_to_global": should_route_to_global(candidate_lang),
            "sources": sanitized_sources,
            "untrusted_blocks": wrapped_blocks,
            "injection_warnings": warnings,
            "historical_matches": historical_matches,
        })

    batch_data = {
        "batch_id": batch_id,
        "generated_at": now_utc.isoformat().replace("+00:00", "Z"),
        "mode": "gemini_subscription_assisted_no_api",
        "prompt_file": str(prompt_path.relative_to(ROOT)) if prompt_path.is_relative_to(ROOT) else prompt_path.name,
        "prompt_version": p_version,
        "prompt_sha256": p_hash,
        "allowed_source_urls": sorted(allowed_urls),
        "total_candidates": len(candidates_payload),
        "total_injection_warnings": total_injection_warnings,
        "candidates": candidates_payload,
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    batch_path = output_dir / f"{date_label}-gemini-batch.json"
    batch_path.write_text(
        json.dumps(batch_data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    instructions_path = output_dir / f"{date_label}-gemini-instrucciones.md"
    instructions_md = (
        f"# Paquete editorial para Gemini (Sin API) — {date_label}\n\n"
        f"- **Batch ID:** `{batch_id}`\n"
        f"- **Candidatos sanitizados:** {len(candidates_payload)}\n"
        f"- **Alertas anti-inyección detectadas:** {total_injection_warnings}\n"
        f"- **Prompt maestro:** `{batch_data['prompt_file']}` (`sha256: {p_hash[:16]}...`)\n\n"
        "## Cómo ejecutarlo con tu suscripción de Gemini (sin API Key)\n\n"
        f"1. En tu sesión de Gemini / Antigravity, indícale:\n"
        f"   > *Procesa `{batch_path.name}` siguiendo estrictamente `{batch_data['prompt_file']}` "
        f"y guarda el JSON resultante en `borradores/{date_label}-gemini-output.json`.*\n"
        f"2. Ejecuta la validación determinista (Etapa 9), archivo (Etapa 11) y compilación (Etapa 10):\n"
        f"   ```bash\n"
        f"   python scripts/ingest_gemini_output.py borradores/{date_label}-gemini-output.json "
        f"--batch borradores/{date_label}-gemini-batch.json\n"
        f"   ```\n"
    )
    instructions_path.write_text(instructions_md, encoding="utf-8")
    return batch_path, instructions_path


def ingest_gemini_output(
    output_json_path: Path,
    *,
    batch_json_path: Path | None = None,
    archive_dir: Path = ARCHIVE_DIR,
    db_path: Path = BUILD_DIR / "observatorio.sqlite",
    site_root: Path = ROOT,
    prompt_path: Path = PROMPT_FILE,
    rebuild_site: bool = True,
) -> dict:
    """Valida e ingesta fichas v3 generadas por Gemini (sin API) aplicando Etapa 9 y trazabilidad."""
    payload = json.loads(output_json_path.read_text(encoding="utf-8"))
    batch_data = json.loads(batch_json_path.read_text(encoding="utf-8")) if batch_json_path else {}

    allowed_urls = set(batch_data.get("allowed_source_urls", [])) if batch_json_path else None
    batch_id = payload.get("batch_id") or batch_data.get("batch_id") or f"manual_{uuid4().hex[:8]}"
    p_hash = batch_data.get("prompt_sha256") or prompt_sha256(prompt_path)
    model_label = str(payload.get("model_label") or "gemini-subscription-assisted")
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    store = ArchiveStore(archive_dir)
    store.ensure_dirs()

    accepted: list[str] = []
    flagged: list[dict] = []
    rejected_blocking: list[dict] = []

    for raw_event in payload.get("events", []):
        event = EventRecord.model_validate(raw_event)
        report = validate_v3_event(event, allowed_source_urls=allowed_urls)

        # Inyectar el ValidationReport determinista en la versión actual del análisis
        current = event.current_analysis()
        if current is not None:
            updated_versions = [
                v.model_copy(update={"validation_report": report})
                if v.version_number == current.version_number
                else v
                for v in event.analysis_versions
            ]
            new_status = "flagged_human_review" if report.status == "flagged_human_review" else "draft_auto"
            event = event.model_copy(
                update={
                    "analysis_versions": updated_versions,
                    "editorial_status": new_status,
                }
            )

        trace = AITrace(
            trace_id=f"trc_{uuid4().hex[:12]}",
            run_id=batch_id,
            event_id=event.event_id,
            stage="etapas_2_a_9_gemini_sin_api",
            model_provider="gemini_subscription_assisted",
            model_id=model_label,
            prompt_name=prompt_path.name,
            prompt_version=str(payload.get("prompt_version") or "v1"),
            prompt_sha256=p_hash,
            input_source_ids=[s.source_id for s in event.sources],
            executed_at=now_iso,
            input_tokens=0,
            output_tokens=0,
            estimated_cost_usd=0.0,
            validation_outcome=report.status,
        )
        store.save_trace(trace)

        if report.blocking_issues:
            rejected_blocking.append({
                "event_id": event.event_id,
                "slug": event.slug,
                "blocking_issues": report.blocking_issues,
                "warnings": report.warnings,
            })
            continue

        store.save_event(event)
        if report.warnings:
            flagged.append({
                "event_id": event.event_id,
                "slug": event.slug,
                "warnings": report.warnings,
            })
        else:
            accepted.append(event.slug)

    # Registrar también trazabilidad de candidatos descartados como Nivel 4
    for rej in payload.get("rejected_candidates", []):
        trace = AITrace(
            trace_id=f"trc_{uuid4().hex[:12]}",
            run_id=batch_id,
            event_id=None,
            stage="etapa_3_descartado_nivel_4",
            model_provider="gemini_subscription_assisted",
            model_id=model_label,
            prompt_name=prompt_path.name,
            prompt_version=str(payload.get("prompt_version") or "v1"),
            prompt_sha256=p_hash,
            executed_at=now_iso,
            estimated_cost_usd=0.0,
            validation_outcome=str(rej.get("relevance_level") or "4_sin_relevancia"),
            human_edit_notes=str(rej.get("relevance_justification") or ""),
        )
        store.save_trace(trace)

    # Reconstruir proyección derivada data/articles.json, índice SQLite + FTS5 y compilar páginas nuevas
    if accepted or flagged:
        from eje_global.archive.writer import rebuild_articles_projection

        rebuild_articles_projection(
            store=store,
            output_path=site_root / "data" / "articles.json",
        )

    sqlite_idx = SQLiteArchiveIndex(db_path)
    sqlite_idx.rebuild_from_store(store)

    if rebuild_site and (accepted or flagged):
        renderer = SiteRenderer(root=site_root)
        refresh = set(accepted) | {item["slug"] for item in flagged}
        renderer.render_all(store, refresh_slugs=refresh)

    return {
        "batch_id": batch_id,
        "accepted_ready_for_review": accepted,
        "saved_flagged_with_warnings": flagged,
        "blocked_by_stage9": rejected_blocking,
        "rejected_level4_logged": len(payload.get("rejected_candidates", [])),
    }
