import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from email.utils import format_datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from eje_global.ai.language import detect_item_language, detect_language, should_route_to_global
from eje_global.archive.sqlite_index import SQLiteArchiveIndex, migrate_sqlite_schema
from eje_global.archive.store import ArchiveStore
from eje_global.build.renderer import SiteRenderer
from eje_global.build.version import resolve_build_version
from eje_global.schemas.models import EventRecord
from scripts import update_news
from scripts.validate_navigation_and_routing import validate_site


class CacheBustingAndLanguageRoutingTests(unittest.TestCase):
    def test_build_version_uses_env_override_and_falls_back_to_git_or_date(self):
        with patch.dict(os.environ, {"BUILD_VERSION": "abc12345"}):
            self.assertEqual(resolve_build_version(), "abc12345")

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("BUILD_VERSION", None)
            ver = resolve_build_version()
            self.assertTrue(len(ver) >= 7)

    def test_language_detector_identifies_spanish_vs_english_and_french_deterministically(self):
        self.assertEqual(
            detect_language("China despliega maniobras navales cerca de Taiwán y eleva la tensión regional."),
            "es",
        )
        self.assertFalse(should_route_to_global("es"))

        en_lang = detect_language("Israel's Eisenkot races to form government before Sunday deadline amid coalition talks.")
        self.assertEqual(en_lang, "en")
        self.assertTrue(should_route_to_global(en_lang))

        fr_lang = detect_language("La France et l'Allemagne négocient un nouvel accord de défense européenne.")
        self.assertEqual(fr_lang, "fr")
        self.assertTrue(should_route_to_global(fr_lang))

        # Titular en inglés acompañado de resumen genérico en español sigue detectándose como inglés
        self.assertEqual(
            detect_item_language(
                "Israel’s Eisenkot races to form government before Sunday deadline",
                "Lectura editorial de los reportes enlazados; separa lo que publican las fuentes.",
            ),
            "en",
        )
        # Titulares en inglés con múltiples nombres propios hispanos no deben confundirse con castellano ni noruego
        self.assertEqual(
            detect_item_language(
                "Venezuela opposition figure Edmundo González returns from exile after escaping Maduro crackdown",
                "Lectura editorial de los reportes enlazados; separa lo que publican las fuentes.",
            ),
            "en",
        )
        self.assertEqual(
            detect_item_language(
                "Canadian pilot angers Cuba by dropping ‘freedom’ leaflets over Havana",
                "Lectura editorial de los reportes enlazados; separa lo que publican las fuentes.",
            ),
            "en",
        )

    def test_sqlite_additive_migration_preserves_existing_rows_without_data_loss(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "legacy.sqlite"
            with sqlite3.connect(db_path) as conn:
                conn.execute(
                    """
                    CREATE TABLE events (
                        event_id TEXT PRIMARY KEY,
                        slug TEXT NOT NULL UNIQUE,
                        headline TEXT NOT NULL
                    )
                    """
                )
                conn.execute(
                    "INSERT INTO events (event_id, slug, headline) VALUES ('evt_1', 'nota-es', 'Nota existente')"
                )

            added = migrate_sqlite_schema(db_path)
            self.assertEqual(
                set(added),
                {"original_language", "route_to_global", "original_headline", "original_summary"},
            )
            # Segunda ejecución es idempotente
            self.assertEqual(migrate_sqlite_schema(db_path), [])

            with sqlite3.connect(db_path) as conn:
                row = conn.execute(
                    "SELECT slug, original_language, route_to_global FROM events WHERE event_id='evt_1'"
                ).fetchone()
            self.assertEqual(row, ("nota-es", "es", 0))

    def test_renderer_applies_cache_busting_routes_non_spanish_to_global_and_passes_validator(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            store = ArchiveStore(tmp / "archive")

            ev_es = EventRecord(
                event_id="evt_es_01",
                slug="2026-12-05-cuba-espacio-aereo",
                schema_version=0,
                editorial_status="published",
                headline="Cuba denuncia una violación de su espacio aéreo sobre La Habana",
                event_summary="Autoridades cubanas reportaron una incursión aérea no autorizada.",
                original_language="es",
                route_to_global=False,
                event_date="2026-12-05",
                updated_at="2026-12-05T10:00:00Z",
                primary_region="america-latina",
                region_label="América Latina",
                regions=["america-latina"],
                strategic_sectors=["Conflicto y seguridad"],
                body=["Cuerpo en español."],
            )
            ev_en = EventRecord(
                event_id="evt_en_01",
                slug="2026-12-05-poland-ukrainian-airspace",
                schema_version=0,
                editorial_status="published",
                headline="Poland threatens intervention in Ukrainian airspace over Russian missiles",
                event_summary="Warsaw weighs air defense measures near NATO eastern flank.",
                original_language="en",
                route_to_global=True,
                original_headline="Poland threatens intervention in Ukrainian airspace over Russian missiles",
                event_date="2026-12-05",
                updated_at="2026-12-05T11:00:00Z",
                primary_region="europa-eurasia",
                region_label="Europa y Eurasia",
                regions=["europa-eurasia"],
                strategic_sectors=["Conflicto y seguridad"],
                body=["English report body."],
            )
            store.save_event(ev_es)
            store.save_event(ev_en)

            idx = SQLiteArchiveIndex(tmp / "observatorio.sqlite")
            idx.rebuild_from_store(store)
            with sqlite3.connect(tmp / "observatorio.sqlite") as conn:
                rows = dict(
                    conn.execute("SELECT slug, route_to_global FROM events").fetchall()
                )
            self.assertEqual(rows["2026-12-05-cuba-espacio-aereo"], 0)
            self.assertEqual(rows["2026-12-05-poland-ukrainian-airspace"], 1)

            renderer = SiteRenderer(root=tmp, build_version="ver20261205")
            renderer.render_all(store, rebuild_articles=True)

            # Validar con el script oficial
            errors = validate_site(root=tmp, archive_dir=tmp / "archive", expected_version="ver20261205")
            self.assertEqual(errors, [])

            # Verificar presencia multi-etiqueta en Agenda Global y ausencia en Europa y Portada
            global_html = (tmp / "regiones" / "global.html").read_text(encoding="utf-8")
            europa_html = (tmp / "regiones" / "europa-eurasia.html").read_text(encoding="utf-8")
            index_html = (tmp / "index.html").read_text(encoding="utf-8")

            self.assertIn(ev_en.slug, global_html)
            self.assertIn("Europa y Eurasia", global_html)
            self.assertIn(">EN<", global_html)
            self.assertNotIn(ev_en.slug, europa_html)
            self.assertNotIn(ev_en.slug, index_html)
            self.assertIn(ev_es.slug, index_html)
            self.assertIn('href="index.html?v=ver20261205"', index_html)
            self.assertIn('href="https://geopolitycs.com/index.html"', index_html)

    def test_fetch_rss_routes_english_story_to_global_while_prioritizing_spanish_and_allowing_cross_lang_topic(self):
        pub_date = format_datetime(datetime.now(timezone.utc))
        feeds = [
            ("BBC World", "https://bbc-world.example/rss"),
            ("DW Español", "https://dw-es.example/rss"),
            ("The Guardian World", "https://guardian.example/rss"),
            ("BBC Mundo", "https://bbc-mundo.example/rss"),
        ]
        xml_by_url = {
            "https://bbc-world.example/rss": f"""<rss><channel><item>
              <title>Poland and NATO warn Russia over missile incursion in Ukrainian airspace</title>
              <description>NATO allies discuss military defense after Russian missiles approach Polish border.</description>
              <link>https://bbc-world.example/nato-poland</link>
              <pubDate>{pub_date}</pubDate>
            </item></channel></rss>""",
            "https://guardian.example/rss": f"""<rss><channel><item>
              <title>NATO and Poland weigh air defense response to Russian missile strikes</title>
              <description>Polish defense officials warn Russia over airspace violations near Ukraine.</description>
              <link>https://guardian.example/nato-poland</link>
              <pubDate>{pub_date}</pubDate>
            </item></channel></rss>""",
            "https://dw-es.example/rss": f"""<rss><channel><item>
              <title>Brasil y Mercosur negocian un tratado comercial estratégico con la Unión Europea</title>
              <description>Los cancilleres del Mercosur debaten aranceles y comercio internacional en Montevideo.</description>
              <link>https://dw-es.example/mercosur-ue</link>
              <pubDate>{pub_date}</pubDate>
            </item></channel></rss>""",
            "https://bbc-mundo.example/rss": f"""<rss><channel><item>
              <title>Mercosur y la Unión Europea avanzan en el tratado comercial pese a diferencias en Brasil</title>
              <description>Gobiernos de América Latina negocian aranceles en la cumbre del Mercosur.</description>
              <link>https://bbc-mundo.example/mercosur-ue</link>
              <pubDate>{pub_date}</pubDate>
            </item></channel></rss>""",
        }

        def fake_urlopen(req, timeout):
            return BytesIO(xml_by_url[req.full_url].encode("utf-8"))

        # Incluso si ya existe una nota en español sobre Polonia/OTAN, la nota en inglés se permite en Agenda Global
        existing = [
            {
                "slug": "2026-12-04-polonia-otan-misiles-rusia",
                "title": "Polonia y la OTAN advierten a Rusia por misiles cerca de Ucrania",
                "excerpt": "Autoridades polacas refuerzan la defensa aérea en la frontera con Ucrania.",
                "original_language": "es",
                "route_to_global": False,
            }
        ]
        report = {}
        with patch.object(update_news, "RSS_FEEDS", feeds), patch(
            "scripts.update_news.urllib.request.urlopen", side_effect=fake_urlopen
        ):
            added = update_news.fetch_rss_news(existing, max_new=4, report=report)

        self.assertEqual(len(added), 2)
        # Prioridad al castellano: el primer artículo propuesto debe ser el de español
        self.assertEqual(added[0]["original_language"], "es")
        self.assertFalse(added[0]["route_to_global"])
        # El segundo (en inglés) conserva su región (europa-eurasia) y se enruta a Agenda Global
        self.assertEqual(added[1]["original_language"], "en")
        self.assertTrue(added[1]["route_to_global"])
        self.assertEqual(added[1]["region"], "europa-eurasia")
        self.assertEqual(len(report["routed_to_global_non_spanish"]), 1)

    def test_global_region_sorts_newest_date_first_and_prioritizes_spanish_within_same_day(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            store = ArchiveStore(tmp / "archive")

            ev_old_es = EventRecord(
                event_id="evt_old_es",
                slug="2026-12-02-acuerdo-multilateral-es",
                schema_version=2,
                headline="Acuerdo multilateral en español de hace días",
                event_summary="Nota global en español de fecha anterior.",
                original_language="es",
                route_to_global=False,
                event_date="2026-12-02",
                published_at="2026-12-02T10:00:00Z",
                updated_at="2026-12-02T10:00:00Z",
                primary_region="global",
                region_label="Agenda global",
                regions=["global"],
            )
            ev_new_en = EventRecord(
                event_id="evt_new_en",
                slug="2026-12-08-new-english-brief",
                schema_version=2,
                headline="New English security brief from today",
                event_summary="Recent English note routed to Agenda Global.",
                original_language="en",
                route_to_global=True,
                event_date="2026-12-08",
                published_at="2026-12-08T18:00:00Z",
                updated_at="2026-12-08T18:00:00Z",
                primary_region="europa-eurasia",
                region_label="Europa y Eurasia",
                regions=["europa-eurasia"],
            )
            ev_new_es = EventRecord(
                event_id="evt_new_es",
                slug="2026-12-08-cumbre-global-es",
                schema_version=2,
                headline="Cumbre global en español de hoy",
                event_summary="Nota global en español del mismo día que la nota en inglés.",
                original_language="es",
                route_to_global=False,
                event_date="2026-12-08",
                published_at="2026-12-08T09:00:00Z",
                updated_at="2026-12-08T09:00:00Z",
                primary_region="global",
                region_label="Agenda global",
                regions=["global"],
            )
            store.save_event(ev_old_es)
            store.save_event(ev_new_en)
            store.save_event(ev_new_es)

            renderer = SiteRenderer(root=tmp, build_version="ver20261208")
            renderer.render_all(store, rebuild_articles=True)

            global_html = (tmp / "regiones" / "global.html").read_text(encoding="utf-8")
            pos_new_es = global_html.index(ev_new_es.slug)
            pos_new_en = global_html.index(ev_new_en.slug)
            pos_old_es = global_html.index(ev_old_es.slug)

            # Fecha más reciente primero (2026-12-08 antes que 2026-12-02),
            # y dentro del mismo día (2026-12-08) español antes que inglés.
            self.assertLess(pos_new_es, pos_new_en)
            self.assertLess(pos_new_en, pos_old_es)

    def test_multilingual_script_detection_and_global_language_filter_pills(self):
        # Alfabetos no latinos y europeos relevantes incluso en titulares cortos
        self.assertEqual(detect_language("غادي آيزنكوت رئيس وزراء إسرائيل"), "ar")
        self.assertEqual(detect_language("گادی آیزنکوت نخست‌وزیر اسرائیل شد", feed_hint="fa"), "fa")
        self.assertEqual(detect_language("В Израиле новое правительство"), "ru")
        self.assertEqual(detect_language("Голова Нацбанку подав у відставку", feed_hint="uk"), "uk")
        self.assertEqual(detect_language("以色列新政府宣誓就职"), "zh")
        self.assertEqual(detect_language("米FRB、金利を引き上げ"), "ja")
        self.assertEqual(detect_language("유엔 안보리 긴급 회의 소집"), "ko")
        self.assertEqual(detect_language("भारत-कनाडा व्यापार समझौता"), "hi")
        self.assertEqual(detect_language("Israels neue Regierung und EU-Sanktionen", feed_hint="de"), "de")
        self.assertEqual(detect_language("Nuovo governo in Israele dopo il voto", feed_hint="it"), "it")
        self.assertEqual(detect_language("İsrail'de yeni hükümet güvenoyu aldı", feed_hint="tr"), "tr")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            store = ArchiveStore(tmp / "archive")
            for idx, (lang, slug, title) in enumerate([
                ("en", "2026-12-10-israel-coalition-en", "Israel parliament approves new coalition government"),
                ("fr", "2026-12-10-israel-coalition-fr", "Israël: le parlement investit le nouveau gouvernement"),
                ("ar", "2026-12-10-ar-abcdef1234", "الكنيست الإسرائيلي يمنح الثقة للحكومة الجديدة"),
            ]):
                store.save_event(
                    EventRecord(
                        event_id=f"evt_multi_{idx}",
                        slug=slug,
                        schema_version=2,
                        headline=title,
                        event_summary="Resumen de contraste.",
                        original_language=lang,
                        route_to_global=True,
                        event_date="2026-12-10",
                        published_at="2026-12-10T10:00:00Z",
                        updated_at="2026-12-10T10:00:00Z",
                        primary_region="oriente-medio",
                        region_label="Oriente Medio",
                        regions=["oriente-medio"],
                    )
                )

            renderer = SiteRenderer(root=tmp, build_version="ver20261210")
            renderer.render_all(store, rebuild_articles=True)
            global_html = (tmp / "regiones" / "global.html").read_text(encoding="utf-8")
            self.assertIn('data-lang-filter="ar"', global_html)
            self.assertIn('data-lang-filter="en"', global_html)
            self.assertIn('data-lang-filter="fr"', global_html)
            self.assertIn('data-lang-code="ar"', global_html)
            self.assertIn(">AR<", global_html)

            css_text = (Path(__file__).resolve().parent.parent / "styles.css").read_text(encoding="utf-8")
            self.assertIn("[hidden]", css_text)
            self.assertIn("display: none !important", css_text)


if __name__ == "__main__":
    unittest.main()
