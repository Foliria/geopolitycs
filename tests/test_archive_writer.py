"""Pruebas unitarias para eje_global.archive.writer (fuente única de verdad e inmutabilidad)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from eje_global import SITE_URL
from eje_global.archive.store import ArchiveStore
from eje_global.archive.writer import rebuild_articles_projection, upsert_event_from_article
from eje_global.schemas.models import CorrectionLog
from scripts import validate_editorial


def _sample_v2_article(
    *,
    slug: str,
    title: str,
    region: str = "oriente-medio",
    region_label: str = "Oriente Medio",
    date: str = "2026-12-06",
    original_language: str = "es",
    route_to_global: bool = False,
) -> dict:
    return {
        "id": str(uuid5(NAMESPACE_URL, f"{SITE_URL}/articulos/{slug}")),
        "slug": slug,
        "title": title,
        "excerpt": "Lectura editorial de los reportes enlazados; separa hechos, análisis y límites.",
        "region": region,
        "region_label": region_label,
        "region_principal": region_label,
        "date": date,
        "fecha_publicacion": f"{date}T10:00:00Z",
        "read_time": "4 min",
        "source_name": "Reuters · El País",
        "source_url": "https://example.org/source-1",
        "is_dossier": False,
        "editorial_schema_version": 2,
        "editorial_review_required": True,
        "corroboration_status": "independencia_no_verificada",
        "nivel_triangulacion": "Medio",
        "categoria_geopolitica": ["seguridad", "diplomacia"],
        "actores_clave": ["Irán", "Estados Unidos"],
        "resumen_neutral": "Resumen factual neutral de los reportes verificados.",
        "selection_reason": "Evento geopolítico corroborado en múltiples feeds.",
        "original_language": original_language,
        "route_to_global": route_to_global,
        "body": [
            "Primer párrafo de análisis geopolítico basado en fuentes verificables.",
            "Segundo párrafo de contexto estructural sin especulación.",
        ],
        "coverage_reports": [],
        "perspectives": [],
        "analysis_lenses": {
            "realista": "Lectura de equilibrio de poder y disuasión estatal.",
            "liberal": "Lectura institucional y de interdependencia comercial.",
            "sintesis": "Síntesis comparada de incentivos estratégicos.",
        },
        "sources": [
            {
                "url": "https://example.org/source-1",
                "medio": "Reuters World",
                "pais_fuente": "GB",
                "region_fuente": "Europa",
                "id_publicador": "reuters",
                "fecha_publicacion": f"{date}T09:00:00Z",
                "titular": title,
                "tipo": "agencia",
                "agenciaCompartida": "Reuters",
                "origen_informativo": "agency:reuters",
                "independiente": False,
                "independenciaVerificada": False,
            }
        ],
    }


class ArchiveWriterTests(unittest.TestCase):
    def test_upsert_creates_immutable_event_and_enforces_route_to_global_for_non_spanish(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = ArchiveStore(Path(tmpdir) / "archive")
            en_article = _sample_v2_article(
                slug="2026-12-06-hormuz-shipping-alert",
                title="Maritime insurers raise risk premiums across the Strait of Hormuz",
                region="oriente-medio",
                region_label="Oriente Medio",
                original_language="en",
                route_to_global=False,  # incluso si entra False, el escritor debe forzar True
            )

            path = upsert_event_from_article(en_article, store=store)
            self.assertIsNotNone(path)
            self.assertTrue(path.is_file())
            self.assertEqual(path.parent.name, "12")
            self.assertEqual(path.parent.parent.name, "2026")

            loaded = store.load_event_by_slug(en_article["slug"])
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.original_language, "en")
            self.assertTrue(loaded.route_to_global)
            self.assertEqual(loaded.primary_region, "oriente-medio")
            self.assertEqual(loaded.editorial_status, "published")

    def test_upsert_never_resurrects_archived_event_and_preserves_corrections(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = ArchiveStore(Path(tmpdir) / "archive")
            article = _sample_v2_article(
                slug="2026-12-06-evento-archivado",
                title="Nota descartada por duplicación editorial",
            )
            upsert_event_from_article(article, store=store)

            event = store.load_event_by_slug(article["slug"])
            self.assertIsNotNone(event)
            archived_corr = CorrectionLog(
                correction_id="cor_arch_1",
                event_id=event.event_id,
                date_utc="2026-12-06T12:00:00Z",
                correction_type="editorial",
                field_changed="editorial_status",
                before_summary="published",
                after_summary="archived",
                reason="Archivado editorial de prueba.",
                author="@Foliria",
            )
            archived_event = event.model_copy(
                update={
                    "editorial_status": "archived",
                    "corrections": [*event.corrections, archived_corr],
                }
            )
            store.save_event(archived_event)

            # Reintentar upsert con el mismo slug/id no debe resucitarlo ni borrar corrections
            res = upsert_event_from_article(article, store=store)
            self.assertIsNone(res)

            after = store.load_event_by_slug(article["slug"])
            self.assertEqual(after.editorial_status, "archived")
            self.assertEqual(len(after.corrections), 1)
            self.assertEqual(after.corrections[0].correction_id, "cor_arch_1")

    def test_upsert_update_preserves_existing_corrections_and_logs_region_change(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = ArchiveStore(Path(tmpdir) / "archive")
            article = _sample_v2_article(
                slug="2026-12-06-reclasificacion-region",
                title="Tensión comercial en el canal de Panamá y puertos del Caribe",
                region="global",
                region_label="Agenda global",
            )
            upsert_event_from_article(article, store=store)

            event = store.load_event_by_slug(article["slug"])
            existing_corr = CorrectionLog(
                correction_id="cor_init_1",
                event_id=event.event_id,
                date_utc="2026-12-06T10:30:00Z",
                correction_type="editorial",
                field_changed="headline",
                before_summary="A",
                after_summary="B",
                reason="Ajuste de titular.",
                author="@Foliria",
            )
            store.append_correction(event.event_id, existing_corr)

            updated_article = dict(article, region="america-latina", region_label="América Latina")
            path = upsert_event_from_article(updated_article, store=store)
            self.assertIsNotNone(path)

            reloaded = store.load_event_by_slug(article["slug"])
            self.assertEqual(reloaded.primary_region, "america-latina")
            self.assertEqual(len(reloaded.corrections), 2)
            self.assertEqual(reloaded.corrections[0].correction_id, "cor_init_1")
            self.assertEqual(reloaded.corrections[1].field_changed, "primary_region")

    def test_rebuild_articles_projection_excludes_archived_and_passes_validate_editorial(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            store = ArchiveStore(tmp / "archive")
            output_json = tmp / "data" / "articles.json"

            es_art = _sample_v2_article(
                slug="2026-12-06-nota-castellano",
                title="Cumbre energética europea acuerda reservas conjuntas de gas natural",
                region="europa-eurasia",
                region_label="Europa y Eurasia",
                original_language="es",
            )
            arch_art = _sample_v2_article(
                slug="2026-12-06-nota-archivada",
                title="Nota que debe quedar fuera de la proyección pública",
            )
            upsert_event_from_article(es_art, store=store)
            upsert_event_from_article(arch_art, store=store)

            arch_ev = store.load_event_by_slug(arch_art["slug"])
            store.save_event(arch_ev.model_copy(update={"editorial_status": "archived"}))

            projected = rebuild_articles_projection(store=store, output_path=output_json)
            self.assertEqual(len(projected), 1)
            self.assertEqual(projected[0]["slug"], es_art["slug"])

            # La proyección debe pasar validate_editorial sin errores
            loaded = json.loads(output_json.read_text(encoding="utf-8"))
            errors = validate_editorial.validate_articles(loaded)
            self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
