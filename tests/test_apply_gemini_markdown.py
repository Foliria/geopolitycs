import tempfile
import unittest
from pathlib import Path

from eje_global.archive.store import ArchiveStore
from eje_global.build.renderer import SiteRenderer
from eje_global.schemas.models import EventRecord, SourceDocument
from scripts.apply_gemini_markdown import (
    apply_markdown_batch,
    parse_markdown_batch,
    validate_entry_prose,
)


class ApplyGeminiMarkdownTests(unittest.TestCase):
    def test_parses_plain_and_bullet_markdown_formats(self):
        sample = """
ACCION: REESCRIBIR
EVENT_ID: 11111111-1111-5111-8111-111111111111
SLUG: 2026-12-12-ejemplo-uno
HEADLINE_NUEVO: Nuevo titular limpio
RESUMEN_NUEVO: Resumen claro y directo sobre un acuerdo bilateral.
CUERPO_NUEVO: |
Primer párrafo periodístico con atribución a dos medios europeos.
lote_02.json
Segundo párrafo sobre las implicaciones estratégicas y económicas.
2026-12-16-lote_01.json
Tercer párrafo de cierre sobrio sobre las variables abiertas.
lote_02.json

- **ACCION:** `ARCHIVAR`
- **EVENT_ID:** `22222222-2222-5222-8222-222222222222`
- **SLUG:** `2026-12-12-ejemplo-dos`
- **MOTIVO_ARCHIVADO:** Nota deportiva sin vínculo geopolítico.
"""
        entries = parse_markdown_batch(sample)
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["accion"], "REESCRIBIR")
        self.assertEqual(len(entries[0]["cuerpo_nuevo"]), 3)
        self.assertFalse(any("lote_02.json" in p or "lote_01.json" in p for p in entries[0]["cuerpo_nuevo"]))
        self.assertEqual(entries[1]["accion"], "ARCHIVAR")
        self.assertIn("deportiva", entries[1]["motivo_archivado"])

    def test_blocks_llm_cliches_and_internal_leaks(self):
        bad = {
            "accion": "REESCRIBIR",
            "headline_nuevo": "Titular normal",
            "resumen_nuevo": "En el tablero geopolítico, cabe señalar que esto ocurrirá con certeza.",
            "cuerpo_nuevo": [
                "La persona editora debe revisar esta nota con lote_03.json incrustado.",
                "Segundo párrafo truncado...",
            ],
        }
        issues = validate_entry_prose(bad)
        joined = " ".join(issues)
        self.assertIn("Clichés LLM", joined)
        self.assertIn("Fugas internas", joined)
        self.assertIn("predictivo determinista", joined)
        self.assertIn("Chips de adjunto", joined)
        self.assertIn("elipsis truncada", joined)

    def test_apply_batch_updates_archive_preserves_language_routing_and_renders_clean_html(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            archive_dir = tmp / "archive"
            store = ArchiveStore(archive_dir)
            store.ensure_dirs()

            ev = EventRecord(
                event_id="33333333-3333-5333-8333-333333333333",
                slug="2026-12-12-fr-test-story",
                schema_version=2,
                editorial_status="published",
                headline="Titre original en français",
                event_summary="Lectura editorial de los reportes enlazados.",
                original_language="fr",
                route_to_global=True,
                event_date="2026-12-12",
                captured_at="2026-12-12T00:00:00Z",
                published_at="2026-12-12T00:00:00Z",
                updated_at="2026-12-12T00:00:00Z",
                primary_region="global",
                region_label="Agenda global",
                regions=["global"],
                sources=[
                    SourceDocument(
                        source_id="src_1",
                        publisher_name="Le Monde",
                        url="https://example.org/fr",
                        original_title="Titre original en français",
                    )
                ],
                body=["Texto robótico original."],
                selection_reason="Se propone para revisión por su posible vínculo.",
                legacy_analysis_lenses={
                    "realista": "Plantilla realista",
                    "liberal": "Plantilla liberal",
                    "sintesis": "Plantilla síntesis",
                },
            )
            store.save_event(ev)

            md = """
ACCION: REESCRIBIR
EVENT_ID: 33333333-3333-5333-8333-333333333333
SLUG: 2026-12-12-fr-test-story
HEADLINE_NUEVO: El Senado aprueba una prórroga presupuestaria provisional
RESUMEN_NUEVO: La votación nocturna evita el cierre administrativo antes de Navidad.
CUERPO_NUEVO: |
El Senado aprobó en la madrugada una financiación transitoria, según reporta Le Monde.
La medida garantiza el funcionamiento de las agencias federales durante el cierre del año.
"""
            report = apply_markdown_batch(
                md,
                batch_label="test_lote",
                archive_dir=archive_dir,
                root=tmp,
                articles_json=tmp / "data" / "articles.json",
                render=True,
            )
            self.assertEqual(report["validation_errors"], [])
            self.assertEqual(report["rewritten"], ["2026-12-12-fr-test-story"])

            saved = store.load_event_by_id(ev.event_id)
            assert saved is not None
            self.assertEqual(saved.original_language, "fr")
            self.assertTrue(saved.route_to_global)
            self.assertEqual(saved.original_headline, "Titre original en français")
            self.assertEqual(saved.informative_summary, "La votación nocturna evita el cierre administrativo antes de Navidad.")
            self.assertTrue(saved.corrections)

            html_page = (tmp / "articulos" / "2026-12-12-fr-test-story.html").read_text(encoding="utf-8")
            self.assertIn("El Senado aprobó en la madrugada", html_page)
            self.assertNotIn("el contenido automatizado parte de titulares y metadatos RSS", html_page)
            self.assertNotIn("Dos lentes de análisis", html_page)
            self.assertNotIn("Razón de selección", html_page)
            self.assertIn("article-methodology-note", html_page)
            self.assertIn("Nota metodológica:", html_page)

    def test_strips_parenthesized_chips_and_cite_markers_and_repo_archive_has_zero_chips(self):
        from eje_global import ARCHIVE_DIR
        from eje_global.ai.validator_stage9 import (
            detect_attachment_chips,
            detect_internal_leaks,
            detect_pipeline_jargon,
        )

        md = """
ACCION: REESCRIBIR
EVENT_ID: 44444444-4444-5444-8444-444444444444
SLUG: 2026-12-16-test-chips
HEADLINE_NUEVO: La UE debate un nuevo lote de ayuda diplomática [cite: 1]
RESUMEN_NUEVO: Bruselas revisa el archivo histórico de acuerdos y el registro judicial internacional.
CUERPO_NUEVO: |
La Unión Europea evalúa un lote de asistencia financiera para Ucrania [cite: 2], según reporta Reuters.

lote_03 (1).json

El Consejo analiza archivos desclasificados y registros oficiales sin mención a metadatos internos.
batch_02 (2).json

La decisión incide en el equilibrio regional y las alianzas de seguridad europeas.

lote_03 (1).json
"""
        entries = parse_markdown_batch(md)
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(len(entry["cuerpo_nuevo"]), 3)
        self.assertNotIn("[cite:", entry["headline_nuevo"])
        self.assertEqual(validate_entry_prose(entry), [])

        # Confirmar detección directa de chips con paréntesis y [cite:], sin falsos positivos en palabras comunes
        self.assertTrue(detect_attachment_chips("lote_03 (1).json"))
        self.assertTrue(detect_attachment_chips("Texto con batch_02 (2).json al final"))
        self.assertTrue(detect_attachment_chips("Cita residual [cite: 4]"))
        self.assertEqual(
            detect_internal_leaks(
                "El gobierno entregó un lote de ayuda y revisó archivos desclasificados y registros judiciales."
            )
            + detect_pipeline_jargon(
                "El gobierno entregó un lote de ayuda y revisó archivos desclasificados y registros judiciales."
            ),
            [],
        )
        self.assertTrue(
            detect_pipeline_jargon("Este despacho agrupado proviene del flujo informativo y archivo JSON.")
        )

        # Invariante permanente: ningún artículo publicado en archive/events/ debe contener chips de adjunto
        store = ArchiveStore(ARCHIVE_DIR)
        for ev in store.load_public_events():
            blob = "\n".join([ev.headline, ev.event_summary, *(ev.body or [])])
            self.assertEqual(
                detect_attachment_chips(blob),
                [],
                f"Chip residual detectado en evento publicado: {ev.slug}",
            )


if __name__ == "__main__":
    unittest.main()
