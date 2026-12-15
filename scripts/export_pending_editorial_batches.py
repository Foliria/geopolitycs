#!/usr/bin/env python3
"""Exporta automáticamente los borradores RSS pendientes de redacción periodística en lotes de 20 para Gemini (sin API)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global import ARCHIVE_DIR
from eje_global.ai.validator_stage9 import is_robotic_rss_article
from eje_global.archive.store import ArchiveStore
from eje_global.schemas.models import EventRecord

DEFAULT_OUTPUT_DIR = ROOT / "borradores" / "lotes_gemini"
PROMPT_REL_PATH = "prompts/transformacion_periodistica_v1.md"


def find_pending_robotic_events(store: ArchiveStore) -> list[EventRecord]:
    """Devuelve eventos publicados en archive/events/ que siguen en borrador robótico RSS."""
    pending: list[EventRecord] = []
    for event in store.load_public_events():
        if is_robotic_rss_article(
            schema_version=event.schema_version,
            informative_summary=event.informative_summary,
            excerpt=event.event_summary,
            body=event.body,
        ):
            pending.append(event)
    pending.sort(key=lambda ev: (ev.event_date, ev.slug), reverse=True)
    return pending


def _serialize_event_for_gemini(event: EventRecord) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "slug": event.slug,
        "date": event.event_date,
        "original_language": event.original_language,
        "route_to_global": event.is_routed_to_global(),
        "region": event.primary_region,
        "region_label": event.region_label,
        "headline": event.headline,
        "event_summary": event.event_summary,
        "body": list(event.body),
        "corroboration_level": event.corroboration_level,
        "triangulation_level": event.triangulation_level,
        "selection_reason": event.selection_reason,
        "sources": [
            {
                "publisher_name": s.publisher_name,
                "url": s.url,
                "country": s.source_country,
                "region": s.source_region,
                "shared_agency": s.shared_agency,
                "language": s.language,
                "published_at": s.published_at,
            }
            for s in event.sources
        ],
        "coverage_reports": list(event.coverage_reports),
    }


def export_pending_batches(
    *,
    archive_dir: Path = ARCHIVE_DIR,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    batch_size: int = 20,
    clean: bool = False,
    today_str: str | None = None,
) -> dict[str, Any]:
    """Agrupa en archivos JSON de tamaño `batch_size` los borradores RSS pendientes de redacción periodística."""
    if batch_size < 1:
        raise ValueError("batch_size debe ser mayor o igual a 1.")

    now_utc = datetime.now(timezone.utc)
    date_label = today_str or now_utc.strftime("%Y-%m-%d")
    store = ArchiveStore(archive_dir)
    pending = find_pending_robotic_events(store)

    if clean and output_dir.exists():
        for old_file in output_dir.glob("lote_*.json"):
            old_file.unlink()
        old_index = output_dir / "INDICE.md"
        if old_index.exists():
            old_index.unlink()

    if not pending:
        return {
            "date": date_label,
            "pending_count": 0,
            "batch_size": batch_size,
            "batch_files": [],
            "index_file": None,
        }

    output_dir.mkdir(parents=True, exist_ok=True)
    batch_files: list[str] = []
    index_rows: list[str] = []

    total_batches = (len(pending) + batch_size - 1) // batch_size
    for batch_idx in range(total_batches):
        chunk = pending[batch_idx * batch_size : (batch_idx + 1) * batch_size]
        filename = f"lote_{batch_idx + 1:02d}.json"
        batch_path = output_dir / filename
        payload = {
            "lote": batch_idx + 1,
            "total_lotes": total_batches,
            "generado_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "prompt_canonico": PROMPT_REL_PATH,
            "cantidad_articulos": len(chunk),
            "articulos": [_serialize_event_for_gemini(ev) for ev in chunk],
        }
        batch_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        rel_path = (
            str(batch_path.relative_to(ROOT))
            if batch_path.is_relative_to(ROOT)
            else str(batch_path)
        )
        batch_files.append(rel_path)
        index_rows.append(
            f"| `Lote {batch_idx + 1:02d}` | `{filename}` | {len(chunk)} | `{chunk[0].event_date}` .. `{chunk[-1].event_date}` |"
        )

    index_path = output_dir / "INDICE.md"
    index_md = (
        f"# Lotes pendientes de transformación periodística (Gemini sin API) — {date_label}\n\n"
        f"- **Artículos pendientes detectados:** {len(pending)}\n"
        f"- **Lotes generados (máx. {batch_size} por archivo):** {total_batches}\n"
        f"- **Prompt canónico:** [`{PROMPT_REL_PATH}`](../../{PROMPT_REL_PATH})\n\n"
        "| Lote | Archivo | Artículos | Rango de fechas |\n"
        "| --- | --- | ---: | --- |\n"
        + "\n".join(index_rows)
        + "\n\n## Cómo procesarlos sin API ($0)\n\n"
        f"1. Abre tu sesión de Gemini, pega el prompt de `{PROMPT_REL_PATH}` y adjunta `lote_01.json` (y sucesivos si hay más de 20).\n"
        "2. Comparte el enlace de Gemini o guarda el Markdown resultante (por ejemplo `borradores/lote_01_gemini.md`).\n"
        "3. Aplica y valida el lote con Etapa 9:\n\n"
        "```bash\n"
        "python scripts/apply_gemini_markdown.py borradores/lote_01_gemini.md --batch-label \"Lote 1\"\n"
        "python scripts/validate_editorial.py\n"
        "python scripts/build_site.py --dist\n"
        "```\n"
    )
    index_path.write_text(index_md, encoding="utf-8")
    rel_index = (
        str(index_path.relative_to(ROOT))
        if index_path.is_relative_to(ROOT)
        else str(index_path)
    )

    return {
        "date": date_label,
        "pending_count": len(pending),
        "batch_size": batch_size,
        "batch_files": batch_files,
        "index_file": rel_index,
    }


def _write_github_output(result: dict[str, Any]) -> str:
    pending_count = result["pending_count"]
    batch_files = result["batch_files"]
    if pending_count == 0:
        summary = (
            "### Redacción periodística (modo Gemini sin API)\n"
            "- Artículos pendientes de transformación periodística: **0**.\n"
        )
    else:
        file_list = "\n".join(f"  - `{path}`" for path in batch_files)
        summary = (
            "### Redacción periodística pendiente (modo Gemini sin API · $0)\n"
            f"- Artículos en borrador RSS pendientes de redacción periodística: **{pending_count}**.\n"
            f"- Lotes de hasta {result['batch_size']} artículos generados automáticamente:\n"
            f"{file_list}\n"
            f"- Índice e instrucciones: `{result['index_file']}`.\n"
            f"- Prompt canónico: `{PROMPT_REL_PATH}`.\n"
            "- Comando de aplicación: `python scripts/apply_gemini_markdown.py <archivo.md> --batch-label \"Lote 1\"`.\n"
        )

    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as fh:
            fh.write(f"pending_count={pending_count}\n")
            fh.write("summary<<EJE_GLOBAL_GEMINI_BATCHES\n")
            fh.write(summary)
            fh.write("EJE_GLOBAL_GEMINI_BATCHES\n")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Exporta borradores RSS pendientes de redacción periodística en lotes de 20 para Gemini sin API."
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=20,
        help="Número máximo de artículos por archivo JSON (por defecto: 20).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directorio de salida para lote_XX.json e INDICE.md.",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Elimina lotes anteriores del directorio de salida antes de exportar.",
    )
    args = parser.parse_args()

    result = export_pending_batches(
        output_dir=args.output_dir,
        batch_size=args.batch_size,
        clean=args.clean,
    )
    summary = _write_github_output(result)
    print(summary, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
