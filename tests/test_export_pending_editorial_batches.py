import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eje_global.archive.store import ArchiveStore
from eje_global.schemas.models import EventRecord, SourceDocument
from scripts.export_pending_editorial_batches import (
    _write_github_output,
    export_pending_batches,
    find_pending_robotic_events,
)


def _make_event(
    *,
    event_id: str,
    slug: str,
    event_date: str = "2026-12-15",
    schema_version: int = 2,
    editorial_status: str = "published",
    informative_summary: str = "",
    event_summary: str = "Lectura editorial de los reportes enlazados; separa lo que publican las fuentes.",
    body: list[str] | None = None,
    original_language: str = "es",
) -> EventRecord:
    return EventRecord(
        event_id=event_id,
        slug=slug,
        schema_version=schema_version,
        editorial_status=editorial_status,
        headline=f"Titular {slug}",
        event_summary=event_summary,
        informative_summary=informative_summary,
        event_date=event_date,
        updated_at=f"{event_date}T12:00:00Z",
        primary_region="europa-eurasia",
        region_label="Europa y Eurasia",
        regions=["europa-eurasia"],
        original_language=original_language,
        route_to_global=(original_language != "es"),
        sources=[
            SourceDocument(
                source_id="src_1",
                url="https://example.org/news",
                publisher_name="Reuters",
                source_country="GB",
                language=original_language,
            )
        ],
        body=body
        if body is not None
        else [
            "Los titulares RSS enlazados de Reuters se agruparon como reportes del mismo acontecimiento.",
            "Corroboración: cobertura múltiple.",
        ],
    )


class ExportPendingEditorialBatchesTests(unittest.TestCase):
    def test_splits_only_pending_robotic_events_into_batches_and_cleans_when_empty(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            archive_dir = tmp / "archive"
            output_dir = tmp / "lotes"
            store = ArchiveStore(archive_dir)

            # 3 borradores robóticos publicados
            for idx in range(1, 4):
                store.save_event(
                    _make_event(
                        event_id=f"evt-robotic-{idx}",
                        slug=f"2026-12-1{idx}-borrador-rss-{idx}",
                        event_date=f"2026-12-1{idx}",
                        original_language="en" if idx == 2 else "es",
                    )
                )
            # 1 artículo ya transformado periodísticamente (NO debe exportarse)
            store.save_event(
                _make_event(
                    event_id="evt-clean-1",
                    slug="2026-12-14-nota-periodistica-limpia",
                    informative_summary="Resumen periodístico limpio y atribuido.",
                    event_summary="Resumen periodístico limpio y atribuido.",
                    body=[
                        "Primer párrafo periodístico con atribución explícita a Reuters.",
                        "Segundo párrafo con contraste de fuentes.",
                        "Tercer párrafo con implicación estratégica sobria.",
                    ],
                )
            )
            # 1 borrador robótico ya archivado (NO debe exportarse)
            store.save_event(
                _make_event(
                    event_id="evt-archived-1",
                    slug="2026-12-14-nota-archivada",
                    editorial_status="archived",
                )
            )

            pending = find_pending_robotic_events(store)
            self.assertEqual(len(pending), 3)

            res = export_pending_batches(
                archive_dir=archive_dir,
                output_dir=output_dir,
                batch_size=2,
                clean=True,
                today_str="2026-12-15",
            )
            self.assertEqual(res["pending_count"], 3)
            self.assertEqual(len(res["batch_files"]), 2)
            self.assertTrue((output_dir / "lote_01.json").is_file())
            self.assertTrue((output_dir / "lote_02.json").is_file())
            self.assertTrue((output_dir / "INDICE.md").is_file())

            lote1 = json.loads((output_dir / "lote_01.json").read_text(encoding="utf-8"))
            lote2 = json.loads((output_dir / "lote_02.json").read_text(encoding="utf-8"))
            self.assertEqual(lote1["cantidad_articulos"], 2)
            self.assertEqual(lote2["cantidad_articulos"], 1)
            self.assertEqual(lote1["prompt_canonico"], "prompts/transformacion_periodistica_v1.md")

            # Verifica que el resumen para GITHUB_OUTPUT incluya los archivos y el prompt
            gh_out = tmp / "gh_output.txt"
            with patch.dict("os.environ", {"GITHUB_OUTPUT": str(gh_out)}, clear=False):
                summary = _write_github_output(res)
            self.assertIn("lote_01.json", summary)
            self.assertIn("prompts/transformacion_periodistica_v1.md", summary)
            self.assertIn("pending_count=3", gh_out.read_text(encoding="utf-8"))

            # Al quedar 0 pendientes con --clean, elimina lotes antiguos
            for ev in pending:
                store.save_event(
                    ev.model_copy(
                        update={
                            "informative_summary": "Resumen periodístico limpio.",
                            "event_summary": "Resumen periodístico limpio.",
                            "body": ["Párrafo periodístico 1.", "Párrafo periodístico 2."],
                        }
                    )
                )
            res_empty = export_pending_batches(
                archive_dir=archive_dir,
                output_dir=output_dir,
                batch_size=2,
                clean=True,
                today_str="2026-12-15",
            )
            self.assertEqual(res_empty["pending_count"], 0)
            self.assertEqual(res_empty["batch_files"], [])
            self.assertFalse((output_dir / "lote_01.json").exists())
            self.assertFalse((output_dir / "INDICE.md").exists())


if __name__ == "__main__":
    unittest.main()
