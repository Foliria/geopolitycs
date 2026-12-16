#!/usr/bin/env python3
"""Aplica de forma determinista y auditada un lote Markdown (.md) de transformación periodística de Gemini.

Valida cada ficha contra el firewall anti-fugas y anti-clichés de Etapa 9, actualiza
inmutablemente `archive/events/` con `CorrectionLog`, sincroniza `data/articles.json`
y recompila únicamente las fichas modificadas y vistas de listado.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global import ARCHIVE_DIR, CONFIG_DIR
from eje_global.ai.validator_stage9 import (
    ATTACHMENT_CHIP_LINE_RE,
    DETERMINISTIC_PREDICTION_RE,
    TRUNCATED_ELLIPSIS_RE,
    _norm_basic,
    detect_attachment_chips,
    detect_internal_leaks,
    detect_llm_cliches,
    detect_pipeline_jargon,
    strip_gemini_artifacts,
)
from eje_global.archive.store import ArchiveStore
from eje_global.archive.writer import rebuild_articles_projection
from eje_global.build.renderer import SiteRenderer
from eje_global.schemas.models import CorrectionLog


def _clean_val(raw: str | None) -> str:
    if not raw:
        return ""
    val = raw.strip()
    if len(val) >= 2 and val.startswith("`") and val.endswith("`"):
        val = val[1:-1].strip()
    return val


def parse_markdown_batch(text: str) -> list[dict[str, Any]]:
    """Extrae bloques de artículos etiquetados con ACCION / EVENT_ID / SLUG / HEADLINE_NUEVO / RESUMEN_NUEVO / CUERPO_NUEVO."""
    normalized = text.replace("\r\n", "\n").strip()
    # Soporta tanto formato plano ("ACCION: REESCRIBIR") como bullets Markdown ("- **ACCION:** `REESCRIBIR`")
    splitter = re.compile(r"(?=^(?:-\s+)?(?:\*\*)?ACCION(?:\*\*)?:(?:\*\*)?\s*)", re.MULTILINE)
    raw_blocks = [b.strip() for b in splitter.split(normalized) if b.strip()]
    entries: list[dict[str, Any]] = []

    field_re = lambda name: re.compile(
        rf"^(?:-\s+)?(?:\*\*)?{name}(?:\*\*)?:(?:\*\*)?\s*(.+)$",
        re.MULTILINE,
    )
    body_re = re.compile(
        r"^(?:-\s+)?(?:\*\*)?CUERPO_NUEVO(?:\*\*)?:(?:\*\*)?\s*\|?\s*\n(.*?)(?=\n(?:-\s+)?(?:\*\*)?(?:LENTE_REALISTA|LENTE_LIBERAL|SINTESIS_ANALITICA|VERIFICACION_HUMANA|###\s+ARTICULO|##\s+REGLAS)|\Z)",
        re.MULTILINE | re.DOTALL,
    )

    for blk in raw_blocks:
        m_acc = field_re("ACCION").search(blk)
        m_slug = field_re("SLUG").search(blk)
        if not m_acc or not m_slug:
            continue
        m_eid = field_re("EVENT_ID").search(blk)
        m_estado = field_re("ESTADO_REVISION").search(blk)
        m_reg = field_re("REGION_SUGERIDA").search(blk)
        m_hl = field_re("HEADLINE_NUEVO").search(blk)
        m_res = field_re("RESUMEN_NUEVO").search(blk)
        m_mot = field_re("MOTIVO_ARCHIVADO").search(blk)
        m_body = body_re.search(blk)

        paragraphs: list[str] = []
        if m_body:
            raw_body = m_body.group(1).strip()
            # Acepta párrafos separados por línea en blanco o por salto simple / lista numerada
            if "\n\n" in raw_body:
                chunks = re.split(r"\n\s*\n", raw_body)
            else:
                chunks = raw_body.splitlines()
            for chunk in chunks:
                clean_lines = [
                    line
                    for line in chunk.splitlines()
                    if line.strip() and not ATTACHMENT_CHIP_LINE_RE.match(line.strip())
                ]
                if not clean_lines:
                    continue
                p = re.sub(r"^\s*\d+\.\s+", "", " ".join(clean_lines).strip())
                p = strip_gemini_artifacts(re.sub(r"\s+", " ", p).strip())
                if not p or ATTACHMENT_CHIP_LINE_RE.match(p):
                    continue
                paragraphs.append(p)

        entries.append(
            {
                "accion": _clean_val(m_acc.group(1)).upper(),
                "estado_revision": _clean_val(m_estado.group(1)).upper() if m_estado else "APROBADO",
                "event_id": _clean_val(m_eid.group(1)) if m_eid else "",
                "slug": _clean_val(m_slug.group(1)),
                "region_sugerida": _clean_val(m_reg.group(1)).lower() if m_reg else "",
                "headline_nuevo": strip_gemini_artifacts(_clean_val(m_hl.group(1))) if m_hl else "",
                "resumen_nuevo": strip_gemini_artifacts(_clean_val(m_res.group(1))) if m_res else "",
                "cuerpo_nuevo": paragraphs,
                "motivo_archivado": _clean_val(m_mot.group(1)) if m_mot else "",
            }
        )
    return entries


def validate_entry_prose(entry: dict[str, Any]) -> list[str]:
    """Ejecuta guardrails anti-fugas, anti-clichés, anti-predicciones y anti-truncado sobre una reescritura."""
    issues: list[str] = []
    if entry["accion"] != "REESCRIBIR":
        return issues

    headline = entry["headline_nuevo"]
    summary = entry["resumen_nuevo"]
    paragraphs = entry["cuerpo_nuevo"]

    if not headline or headline.upper() == "IGUAL":
        pass
    elif TRUNCATED_ELLIPSIS_RE.search(headline):
        issues.append("HEADLINE_NUEVO termina en elipsis truncada.")

    if not summary:
        issues.append("Falta RESUMEN_NUEVO.")
    elif TRUNCATED_ELLIPSIS_RE.search(summary):
        issues.append("RESUMEN_NUEVO termina en elipsis truncada.")

    if len(paragraphs) < 2:
        issues.append(f"CUERPO_NUEVO debe tener al menos 2 párrafos (tiene {len(paragraphs)}).")

    all_fields = [headline, summary, *paragraphs]
    joined = "\n".join(x for x in all_fields if x)
    leaks = detect_internal_leaks(joined) + detect_pipeline_jargon(joined)
    if leaks:
        issues.append(f"Fugas internas detectadas: {leaks}")
    cliches = detect_llm_cliches(joined)
    if cliches:
        issues.append(f"Clichés LLM detectados: {cliches}")
    det = DETERMINISTIC_PREDICTION_RE.findall(_norm_basic(joined))
    if det:
        issues.append(f"Lenguaje predictivo determinista: {det}")
    chips = detect_attachment_chips(joined)
    if chips:
        issues.append(f"Chips de adjunto de Gemini detectados: {chips}")
    for idx, para in enumerate(paragraphs, 1):
        if TRUNCATED_ELLIPSIS_RE.search(para):
            issues.append(f"Párrafo #{idx} termina en elipsis truncada.")

    return issues


def apply_markdown_batch(
    markdown_text: str,
    *,
    batch_label: str = "lote",
    archive_dir: Path = ARCHIVE_DIR,
    root: Path = ROOT,
    articles_json: Path | None = None,
    author: str = "@editorial-gemini",
    render: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    entries = parse_markdown_batch(markdown_text)
    if not entries:
        raise ValueError("No se encontraron fichas válidas con etiquetas ACCION / SLUG en el Markdown.")

    store = ArchiveStore(archive_dir)
    taxonomy = json.loads((CONFIG_DIR / "taxonomy.json").read_text(encoding="utf-8"))
    valid_regions: dict[str, dict[str, str]] = taxonomy["regions"]

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    report: dict[str, Any] = {
        "batch_label": batch_label,
        "parsed": len(entries),
        "rewritten": [],
        "archived": [],
        "skipped": [],
        "validation_errors": [],
    }

    refresh_slugs: set[str] = set()
    for entry in entries:
        slug = entry["slug"]
        if entry["estado_revision"] == "RECHAZADO" or entry["accion"] == "CONSERVAR":
            report["skipped"].append({"slug": slug, "reason": entry["estado_revision"] or entry["accion"]})
            continue

        event = (
            (store.load_event_by_id(entry["event_id"]) if entry["event_id"] and entry["event_id"] != "N/A" else None)
            or store.load_event_by_slug(slug)
        )
        if event is None:
            report["validation_errors"].append({"slug": slug, "issues": ["Evento no encontrado en archive/events/."]})
            continue
        if event.slug != slug:
            report["validation_errors"].append(
                {"slug": slug, "issues": [f"Conflicto event_id/slug: {event.slug} != {slug}"]}
            )
            continue
        if event.editorial_status == "archived":
            report["skipped"].append({"slug": slug, "reason": "ya_archivado"})
            continue

        prose_issues = validate_entry_prose(entry)
        if prose_issues:
            report["validation_errors"].append({"slug": slug, "issues": prose_issues})
            continue

        new_corrections = list(event.corrections)
        updates: dict[str, Any] = {"updated_at": now_iso}

        if entry["accion"] == "ARCHIVAR":
            corr_id = f"cor_ed_arch_{event.event_id[:12]}"
            reason = entry["motivo_archivado"] or f"Archivado editorial ({batch_label}): sin vínculo geopolítico demostrable."
            updates["editorial_status"] = "archived"
            if not any(c.correction_id == corr_id for c in new_corrections):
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
                        author=author,
                    )
                )
            updates["corrections"] = new_corrections
            if not dry_run:
                store.save_event(event.model_copy(update=updates))
            report["archived"].append(slug)
            continue

        if entry["accion"] == "REESCRIBIR":
            new_headline = (
                event.headline
                if not entry["headline_nuevo"] or entry["headline_nuevo"].upper() == "IGUAL"
                else entry["headline_nuevo"]
            )
            updates["original_headline"] = event.original_headline or event.headline
            updates["original_summary"] = event.original_summary or event.event_summary
            updates["headline"] = new_headline
            updates["event_summary"] = entry["resumen_nuevo"]
            updates["informative_summary"] = entry["resumen_nuevo"]
            updates["body"] = list(entry["cuerpo_nuevo"])

            reg_sug = entry["region_sugerida"]
            if reg_sug and reg_sug != "igual" and reg_sug in valid_regions and reg_sug != event.primary_region:
                updates["primary_region"] = reg_sug
                updates["region_label"] = valid_regions[reg_sug]["label"]
                updates["regions"] = [reg_sug]

            corr_id = f"cor_ed_rw_{batch_label}_{event.event_id[:12]}"
            if not any(c.correction_id == corr_id for c in new_corrections):
                new_corrections.append(
                    CorrectionLog(
                        correction_id=corr_id,
                        event_id=event.event_id,
                        date_utc=now_iso,
                        correction_type="editorial",
                        field_changed="body",
                        before_summary=f"Plantilla RSS ({len(event.body)} párrafos)",
                        after_summary=f"Redacción periodística ({len(entry['cuerpo_nuevo'])} párrafos)",
                        reason=f"Transformación periodística editorial ({batch_label}) validada con Stage 9.",
                        author=author,
                    )
                )
            updates["corrections"] = new_corrections
            if not dry_run:
                store.save_event(event.model_copy(update=updates))
            report["rewritten"].append(slug)
            refresh_slugs.add(slug)

    if report["validation_errors"]:
        return report

    if not dry_run:
        target_json = articles_json or (root / "data" / "articles.json")
        rebuild_articles_projection(store=store, archive_dir=archive_dir, output_path=target_json)
        if render:
            renderer = SiteRenderer(root)
            build_stats = renderer.render_all(
                store,
                rebuild_articles=False,
                refresh_slugs=refresh_slugs,
                prune_archived=True,
            )
            report["build_stats"] = build_stats

    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Aplica un archivo Markdown (.md) de transformación periodística sobre archive/events/."
    )
    parser.add_argument("markdown_file", type=Path, help="Archivo .md con las fichas propuestas.")
    parser.add_argument("--batch-label", default="lote_01", help="Etiqueta del lote para trazabilidad.")
    parser.add_argument("--dry-run", action="store_true", help="Valida sin escribir cambios.")
    parser.add_argument("--no-render", action="store_true", help="No recompila HTML tras actualizar archive/.")
    args = parser.parse_args()

    text = args.markdown_file.read_text(encoding="utf-8")
    result = apply_markdown_batch(
        text,
        batch_label=args.batch_label,
        render=not args.no_render,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["validation_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
