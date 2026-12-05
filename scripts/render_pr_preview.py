#!/usr/bin/env python3
"""Genera una hoja de revisión editorial en Markdown para Pull Requests (Fase 3).

Permite inspeccionar en segundos el semáforo de Etapa 9, las fuentes con su origen/agencia,
la separación entre hechos corroborados y no corroborados, las 4 perspectivas teóricas,
los 4 escenarios prospectivos y cualquier alerta anti-fugas o anti-clichés.

Uso:
  python scripts/render_pr_preview.py --gemini-output borradores/2026-12-05-gemini-output.json \
      --batch borradores/2026-12-05-gemini-batch.json
  python scripts/render_pr_preview.py --slugs slug-1 slug-2 --output borradores/pr-preview.md
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global import ARCHIVE_DIR
from eje_global.ai.validator_stage9 import validate_v3_event
from eje_global.archive.store import ArchiveStore
from eje_global.schemas.models import EventRecord, ValidationReport

SCHOOL_LABELS = {
    "realismo_politico": "Realismo Político",
    "economia_politica_internacional": "Economía Política Internacional",
    "constructivismo": "Constructivismo",
    "teoria_critica": "Teoría Crítica",
}

SCENARIO_LABELS = {
    "continuidad": "Continuidad",
    "escalada": "Escalada",
    "desescalada": "Desescalada",
    "transformacion_estructural": "Transformación estructural",
}


def _status_badge(report: ValidationReport) -> str:
    if report.blocking_issues:
        return "🔴 Bloqueado (Etapa 9)"
    if report.warnings:
        return "🟡 Revisión con advertencias"
    if report.status == "legacy_unvalidated":
        return "⚪ Legado (sin esquema v3)"
    return "🟢 Listo para revisión humana"


def render_pr_review_markdown(
    events: list[EventRecord],
    *,
    allowed_source_urls: set[str] | None = None,
    rejected_candidates: list[dict] | None = None,
    batch_id: str | None = None,
) -> str:
    """Construye la hoja de revisión editorial en Markdown lista para comentar en un PR."""
    lines: list[str] = [
        "# Hoja de Revisión Editorial — EJE GLOBAL",
        "",
    ]
    if batch_id:
        lines.append(f"- **Lote (`batch_id`):** `{batch_id}`")
    lines.append(f"- **Fichas evaluadas:** {len(events)}")
    if rejected_candidates:
        lines.append(f"- **Descartados Nivel 4 (sin relevancia geopolítica):** {len(rejected_candidates)}")
    lines.append("")

    if not events:
        lines.append("> No hay fichas para revisar en este lote.")
        return "\n".join(lines) + "\n"

    evaluated: list[tuple[EventRecord, ValidationReport]] = [
        (ev, validate_v3_event(ev, allowed_source_urls=allowed_source_urls))
        for ev in events
    ]

    # Tabla resumen de semáforo
    lines.extend([
        "## Semáforo de Etapa 9",
        "",
        "| Estado | Región | Relevancia | Corroboración | Fuentes | Titular |",
        "|---|---|---|---|---:|---|",
    ])
    for ev, rep in evaluated:
        badge = _status_badge(rep)
        rel = ev.relevance_level or "—"
        lines.append(
            f"| {badge} | {ev.region_label} | `{rel}` | `{ev.corroboration_level}` "
            f"| {len(ev.sources)} | **{ev.headline}** (`{ev.slug}`) |"
        )
    lines.append("")

    # Detalle colapsable por ficha
    for idx, (ev, rep) in enumerate(evaluated, start=1):
        badge = _status_badge(rep)
        lines.extend([
            f"## {idx}. {ev.headline}",
            "",
            f"- **Semáforo:** {badge}",
            f"- **Slug / Fecha / Región:** `{ev.slug}` · {ev.event_date} · **{ev.region_label}**",
            f"- **Actores:** {', '.join(ev.actor_names) if ev.actor_names else 'Sin registrar'}",
            f"- **Resumen:** {ev.event_summary}",
            "",
        ])

        if rep.blocking_issues:
            lines.append("### 🔴 Bloqueos detectados por Etapa 9")
            for issue in rep.blocking_issues:
                lines.append(f"- {issue}")
            lines.append("")

        if rep.warnings:
            lines.append("### 🟡 Advertencias de estilo / cobertura")
            for warn in rep.warnings:
                lines.append(f"- {warn}")
            lines.append("")

        lines.append("<details>")
        lines.append("<summary>Inspeccionar fuentes, claims, 4 escuelas teóricas y escenarios</summary>")
        lines.append("")

        # Fuentes
        lines.append("#### Fuentes registradas")
        if ev.sources:
            lines.append("| ID | Medio | Tipo | Cable / Agencia | País | URL |")
            lines.append("|---|---|---|---|---|---|")
            for src in ev.sources:
                agency = src.shared_agency or "independiente/propio"
                country = src.source_country or "—"
                url_md = f"[enlace]({src.url})" if src.url else "sin URL"
                lines.append(
                    f"| `{src.source_id}` | {src.publisher_name} | `{src.source_tier}` "
                    f"| {agency} | {country} | {url_md} |"
                )
        else:
            lines.append(f"- Referencia histórica sin URL externa: `{ev.source_name}`")
        lines.append("")

        # Claims
        if ev.claims:
            corroborated = [c for c in ev.claims if c.epistemic_status == "hecho_corroborado"]
            others = [c for c in ev.claims if c.epistemic_status != "hecho_corroborado"]
            lines.append("#### Capa 1 · Hechos corroborados vs. no corroborados")
            for c in corroborated:
                lines.append(f"- ✅ **`{c.claim_id}`**: {c.text} *(fuentes: {', '.join(c.supporting_source_ids)})*")
            for c in others:
                lines.append(f"- ⚠️ **`{c.claim_id}` [`{c.epistemic_status}`]**: {c.text}")
            lines.append("")

        # 4 escuelas + escenarios
        analysis = ev.current_analysis()
        if analysis is not None:
            lines.append("#### Capa 3 · Cuatro perspectivas teóricas")
            for key, label in SCHOOL_LABELS.items():
                persp = analysis.theoretical_perspectives.get(key)
                if persp and persp.evidencia_suficiente:
                    concepts = ", ".join(persp.conceptos_utilizados)
                    lines.append(f"- **{label}** (`evidencia_suficiente=True` · conceptos: *{concepts}*): {persp.pregunta_analitica}")
                else:
                    lines.append(f"- **{label}**: evidencia insuficiente declarada explícitamente.")
            lines.append("")

            if analysis.prospective_scenarios:
                lines.append("#### Capa 4 · Escenarios prospectivos (no predictivos)")
                for sc in analysis.prospective_scenarios:
                    sc_label = SCENARIO_LABELS.get(sc.tipo, sc.tipo)
                    indicators = "; ".join(sc.indicadores_observables) if sc.indicadores_observables else "sin indicadores"
                    lines.append(f"- **{sc_label}** — *{sc.titulo or sc_label}*. Indicadores: {indicators}.")
                lines.append("")

        lines.append("</details>")
        lines.append("")

    if rejected_candidates:
        lines.extend([
            "## Candidatos descartados en Etapa 3 (Nivel 4 — Sin relevancia geopolítica)",
            "",
        ])
        for rej in rejected_candidates:
            cid = rej.get("candidate_id", "—")
            just = rej.get("relevance_justification", "Sin justificación")
            lines.append(f"- `{cid}`: {just}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Genera una hoja de revisión editorial en Markdown para PRs de EJE GLOBAL."
    )
    parser.add_argument("--gemini-output", type=Path, help="Ruta a *-gemini-output.json")
    parser.add_argument("--batch", type=Path, default=None, help="Ruta opcional a *-gemini-batch.json (lista cerrada de URLs)")
    parser.add_argument("--slugs", nargs="*", help="Slugs existentes en archive/ para generar vista de revisión")
    parser.add_argument("--output", type=Path, default=None, help="Archivo Markdown destino (si se omite, imprime en stdout)")
    args = parser.parse_args()

    events: list[EventRecord] = []
    allowed_urls: set[str] | None = None
    rejected: list[dict] | None = None
    batch_id: str | None = None

    if args.gemini_output:
        payload = json.loads(args.gemini_output.read_text(encoding="utf-8"))
        batch_id = payload.get("batch_id")
        rejected = payload.get("rejected_candidates") or []
        events = [EventRecord.model_validate(raw) for raw in payload.get("events", [])]
        if args.batch and args.batch.is_file():
            batch_data = json.loads(args.batch.read_text(encoding="utf-8"))
            allowed_urls = set(batch_data.get("allowed_source_urls", []))
    elif args.slugs:
        store = ArchiveStore(ARCHIVE_DIR)
        for slug in args.slugs:
            ev = store.load_event_by_slug(slug)
            if ev is not None:
                events.append(ev)
    else:
        parser.error("Debes proporcionar --gemini-output o --slugs.")

    md = render_pr_review_markdown(
        events,
        allowed_source_urls=allowed_urls,
        rejected_candidates=rejected,
        batch_id=batch_id,
    )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(md, encoding="utf-8")
        print(f"[OK] Hoja de revisión generada en {args.output}")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
