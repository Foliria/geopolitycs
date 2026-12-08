import tempfile
import unittest
from pathlib import Path

from eje_global import ARCHIVE_DIR, ROOT
from eje_global.ai.validator_stage9 import (
    detect_internal_leaks,
    detect_llm_cliches,
    validate_v3_event,
)
from eje_global.archive.sqlite_index import SQLiteArchiveIndex
from eje_global.archive.store import ArchiveStore
from eje_global.build.renderer import SiteRenderer
from eje_global.schemas.models import EventRecord
from scripts.audit_legacy_cleanup import run_legacy_cleanup
from scripts.render_pr_preview import render_pr_review_markdown
from tests.test_archive_and_renderer import _sample_v3_event


class Phase3CleanupAndGuardrailsTests(unittest.TestCase):
    def test_renderer_and_fts5_exclude_archived_events_while_preserving_archive_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            store = ArchiveStore(tmp / "archive")
            pub = _sample_v3_event(event_id="evt_pub_01", slug="2026-12-05-evento-publico")
            arch = _sample_v3_event(event_id="evt_arch_01", slug="2026-12-05-evento-archivado").model_copy(
                update={"editorial_status": "archived", "headline": "Nota archivada sobre ratas"}
            )
            store.save_event(pub)
            store.save_event(arch)

            # Simular un HTML previo del evento archivado para comprobar poda
            stale_html = tmp / "articulos" / f"{arch.slug}.html"
            stale_html.parent.mkdir(parents=True, exist_ok=True)
            stale_html.write_text("<html>stale</html>", encoding="utf-8")

            renderer = SiteRenderer(root=tmp)
            stats = renderer.render_all(store, rebuild_articles=True, prune_archived=True)

            self.assertEqual(stats["total_events"], 1)
            self.assertEqual(stats["archived_events"], 1)
            self.assertEqual(stats["archived_pruned"], 1)
            self.assertFalse(stale_html.exists())
            self.assertTrue((tmp / "articulos" / f"{pub.slug}.html").is_file())
            self.assertNotIn(arch.slug, (tmp / "index.html").read_text(encoding="utf-8"))
            self.assertNotIn(arch.slug, (tmp / "sitemap.xml").read_text(encoding="utf-8"))
            # El archivo inmutable sigue conservando ambos JSON
            self.assertEqual(len(store.load_all_events()), 2)
            self.assertEqual(len(store.load_public_events()), 1)

            idx = SQLiteArchiveIndex(tmp / "observatorio.sqlite")
            idx.rebuild_from_store(store)
            self.assertEqual(idx.search_events("ratas"), [])
            self.assertEqual(len(idx.search_events("ratas", include_archived=True)), 1)

    def test_stage9_blocks_internal_leaks_truncated_rss_and_excessive_llm_cliches(self):
        base = _sample_v3_event()

        # 1. Fuga de instrucción interna + resumen truncado con "..."
        leaked = base.model_copy(
            update={
                "event_summary": "La persona editora debe confirmar esta nota antes de publicar...",
                "informative_summary": "Resumen de la reseña RSS de agencia externa...",
            }
        )
        rep_leak = validate_v3_event(leaked)
        self.assertTrue(any("internal_leak_detected" in b for b in rep_leak.blocking_issues))
        self.assertTrue(any("truncated_rss_excerpt_detected" in b for b in rep_leak.blocking_issues))

        # 2. Un cliché LLM genera warning (no bloquea por sí solo)
        one_cliche_analysis = base.analysis_versions[0].model_copy(deep=True)
        one_cliche_analysis.theoretical_perspectives["realismo_politico"].interpretacion = (
            "En el complejo tablero regional, las maniobras navales elevan la disuasión marítima."
        )
        one_cliche_event = base.model_copy(update={"analysis_versions": [one_cliche_analysis]})
        rep_warn = validate_v3_event(one_cliche_event)
        self.assertFalse(any("llm_cliche_excess" in b for b in rep_warn.blocking_issues))
        self.assertTrue(any("llm_cliche_warning" in w for w in rep_warn.warnings))

        # 3. Tres o más clichés distintos bloquean la ficha
        cliche_heavy_analysis = base.analysis_versions[0].model_copy(deep=True)
        cliche_heavy_analysis.theoretical_perspectives["realismo_politico"].interpretacion = (
            "En el complejo tablero geopolítico, es importante destacar que el estrecho "
            "juega un papel crucial sin lugar a dudas en la seguridad."
        )
        cliche_heavy_event = base.model_copy(update={"analysis_versions": [cliche_heavy_analysis]})
        rep_block = validate_v3_event(cliche_heavy_event)
        self.assertTrue(any("llm_cliche_excess" in b for b in rep_block.blocking_issues))
        self.assertGreaterEqual(len(detect_llm_cliches(cliche_heavy_analysis.theoretical_perspectives["realismo_politico"].interpretacion)), 3)
        self.assertTrue(detect_internal_leaks("La persona editora debe validar."))

    def test_pr_preview_markdown_renders_semaphore_sources_theories_and_rejected(self):
        event = _sample_v3_event()
        md = render_pr_review_markdown(
            [event],
            allowed_source_urls={"https://bbc.example/ormuz", "https://dw.example/ormuz"},
            rejected_candidates=[
                {
                    "candidate_id": "cand_009",
                    "relevance_level": "4_sin_relevancia",
                    "relevance_justification": "Nota deportiva local.",
                }
            ],
            batch_id="batch_2026-12-05_test",
        )
        self.assertIn("# Hoja de Revisión Editorial — EJE GLOBAL", md)
        self.assertIn("batch_2026-12-05_test", md)
        self.assertIn("Realismo Político", md)
        self.assertIn("Economía Política Internacional", md)
        self.assertIn("Hechos corroborados vs. no corroborados", md)
        self.assertIn("Nota deportiva local.", md)

    def test_legacy_cleanup_is_immutable_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            store = ArchiveStore(tmp / "archive")
            ev_g4 = EventRecord(
                event_id="evt_g4_test",
                slug="2026-12-02-oms-acuerdo-pandemias-pabs-cooperacion-sanitaria",
                schema_version=0,
                editorial_status="legacy_limited",
                headline="Acuerdo de pandemias OMS",
                event_summary="Resumen limpio.",
                event_date="2026-12-02",
                updated_at="2026-12-02T00:00:00Z",
                primary_region="oriente-medio",
                region_label="Oriente Medio",
                regions=["oriente-medio"],
                source_name="OMS · Reuters",
                body=[
                    "Párrafo propio original 1.",
                    "Párrafo propio original 2.",
                    "Contraste de cobertura: la ficha menciona OMS, pero no conserva URL.",
                    "Relevancia geopolítica: plantilla repetida.",
                ],
            )
            ev_noise = EventRecord(
                event_id="evt_noise_test",
                slug="2026-12-03-el-monje-budista-que-entreno-a-ratas-superestrella-para-detectar-minas-t",
                schema_version=0,
                editorial_status="published",
                headline="El monje budista y las ratas",
                event_summary="Curiosidad.",
                event_date="2026-12-03",
                updated_at="2026-12-03T00:00:00Z",
                primary_region="europa-eurasia",
                region_label="Europa y Eurasia",
                regions=["europa-eurasia"],
                body=["Curiosidad."],
            )
            store.save_event(ev_g4)
            store.save_event(ev_noise)

            res1 = run_legacy_cleanup(
                archive_dir=tmp / "archive",
                data_file=tmp / "missing_articles.json",
                site_root=tmp,
                db_path=tmp / "observatorio.sqlite",
                apply=True,
                rebuild_site=True,
            )
            self.assertEqual(len(res1["tails_cleaned"]), 1)
            self.assertEqual(len(res1["regions_fixed"]), 1)
            self.assertEqual(len(res1["archived_non_geopolitical"]), 1)

            cleaned_g4 = store.load_event_by_id("evt_g4_test")
            self.assertEqual(cleaned_g4.primary_region, "global")
            self.assertEqual(cleaned_g4.body, ["Párrafo propio original 1.", "Párrafo propio original 2."])
            self.assertEqual(len(cleaned_g4.corrections), 2)

            archived_noise = store.load_event_by_id("evt_noise_test")
            self.assertIsNotNone(archived_noise)
            self.assertEqual(archived_noise.editorial_status, "archived")
            self.assertEqual(len(archived_noise.corrections), 1)
            self.assertFalse((tmp / "articulos" / f"{ev_noise.slug}.html").exists())

            # Segunda ejecución: 100% idempotente (0 cambios adicionales)
            res2 = run_legacy_cleanup(
                archive_dir=tmp / "archive",
                data_file=tmp / "missing_articles.json",
                site_root=tmp,
                db_path=tmp / "observatorio.sqlite",
                apply=True,
                rebuild_site=False,
            )
            self.assertEqual(res2["tails_cleaned"], [])
            self.assertEqual(res2["regions_fixed"], [])
            self.assertEqual(res2["archived_non_geopolitical"], [])
            self.assertEqual(len(store.load_event_by_id("evt_g4_test").corrections), 2)

    def test_repository_archive_invariants_after_phase3_cleanup(self):
        store = ArchiveStore(ARCHIVE_DIR)
        all_events = store.load_all_events()
        public_events = store.load_public_events()
        archived_events = [e for e in all_events if e.editorial_status == "archived"]

        # Ningún registro histórico fue eliminado de archive/
        self.assertGreaterEqual(len(all_events), 101)
        self.assertGreaterEqual(len(archived_events), 19)
        self.assertEqual(len(public_events), len(all_events) - len(archived_events))

        # Todos los 59 artículos de redacción propia están libres de párrafos de cola robóticos
        legacy_limited = [e for e in public_events if e.editorial_status == "legacy_limited"]
        self.assertEqual(len(legacy_limited), 59)
        for ev in legacy_limited:
            for paragraph in ev.body:
                self.assertFalse(paragraph.startswith("Contraste de cobertura:"), ev.slug)
                self.assertFalse(paragraph.startswith("Relevancia geopolítica:"), ev.slug)
            html_path = ROOT / "articulos" / f"{ev.slug}.html"
            self.assertTrue(html_path.is_file(), ev.slug)
            html_text = html_path.read_text(encoding="utf-8")
            self.assertNotIn("el contenido automatizado parte de titulares y metadatos RSS", html_text, ev.slug)

        # Ningún evento archivado tiene página HTML pública ni entrada en sitemap.xml
        sitemap_text = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
        for ev in archived_events:
            self.assertFalse((ROOT / "articulos" / f"{ev.slug}.html").exists(), ev.slug)
            self.assertNotIn(f"/articulos/{ev.slug}.html", sitemap_text)
            self.assertTrue(ev.corrections, f"{ev.slug} debe conservar CorrectionLog")


if __name__ == "__main__":
    unittest.main()
