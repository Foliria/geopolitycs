from io import BytesIO
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import update_news


class NewsAggregationTests(unittest.TestCase):
    def test_rejects_domestic_military_justice_without_geopolitical_context(self):
        story = (
            "La ejecución por fusilamiento de Nidal Hasan se reprograma al sábado. "
            "Las autoridades de Estados Unidos aplazaron la ejecución de un condenado por un tiroteo "
            "en una base militar."
        )

        self.assertFalse(update_news.is_geopolitical(story))

    def test_rejects_business_profile_without_cross_border_geopolitical_context(self):
        story = (
            "Cómo el fallecido magnate Warren Buffett se convirtió en el inversor más exitoso del mundo."
        )

        self.assertFalse(update_news.is_geopolitical(story))

    def test_contextualizes_regional_government_change_as_geopolitical(self):
        story = (
            "Netanyahu busca frenar la formación de gobierno de Eisenkot en Israel y negocia "
            "el apoyo de una coalición parlamentaria."
        )

        self.assertTrue(update_news.is_geopolitical(story))
        analysis = update_news._geopolitical_analysis(story)
        self.assertIn("Oriente Medio", analysis)
        self.assertIn("política exterior", analysis)
        self.assertIn("posible efecto", analysis)

    def test_nuclear_deterrence_analysis_is_not_mislabeled_as_government_formation(self):
        story = (
            "Dinamarca busca protección bajo el paraguas nuclear de Francia. "
            "La primera ministra danesa se suma a la iniciativa de disuasión nuclear."
        )

        analysis = update_news._geopolitical_analysis(story)

        self.assertIn("disuasión", analysis)
        self.assertNotIn("formación de gobierno", analysis)

    def test_includes_cultural_diplomacy_and_air_patrols_in_geopolitical_scope(self):
        cultural_story = (
            "La UNESCO reconoce patrimonio cultural inmaterial en varios países, "
            "un ejemplo de diplomacia cultural y poder blando."
        )
        security_story = (
            "Japón y China despliegan patrullas aéreas y cazas cerca de aguas disputadas."
        )
        business_story = (
            "Jensen Huang comparece ante el Senado de EE. UU. por el caso Nvidia."
        )
        security_model_story = (
            "El macrojuicio contra las maras en El Salvador plantea si se consolida el modelo "
            "de seguridad de Bukele y por qué su réplica enfrenta límites fuera de El Salvador."
        )

        self.assertTrue(update_news.is_geopolitical(cultural_story))
        self.assertIn("cultura", update_news._geopolitical_analysis(cultural_story))
        self.assertTrue(update_news.is_geopolitical(security_story))
        self.assertIn("cálculos de seguridad", update_news._geopolitical_analysis(security_story))
        self.assertTrue(update_news.is_geopolitical(business_story))
        self.assertTrue(update_news.is_geopolitical(security_model_story))

    def test_includes_china_geoeconomics_and_indopacific_maritime_issues(self):
        stories = [
            "Pekín amplía los controles de exportación de tierras raras y semiconductores.",
            "Beijing anuncia un nuevo tramo de la iniciativa Belt and Road.",
            "China y Filipinas disputan la libertad de navegación en el mar de China Meridional.",
        ]

        for story in stories:
            with self.subTest(story=story):
                self.assertTrue(update_news.is_geopolitical(story))
                region, _, clear = update_news._region_confidence(story)
                self.assertEqual(region, "indo-pacifico")
                self.assertTrue(clear)

        analysis = update_news._geopolitical_analysis(stories[0])
        self.assertIn("cadenas de suministro", analysis)
        self.assertIn("autonomía estratégica", analysis)
        self.assertIn(
            "economía y dependencias estratégicas",
            update_news._selection_reason(stories[0]),
        )

        maritime_analysis = update_news._geopolitical_analysis(stories[2])
        self.assertIn("soberanía", maritime_analysis)
        lenses = update_news._analysis_lenses(stories[2])
        self.assertIn("poder, alianzas o soberanía", lenses["realista"])
        self.assertIn("instituciones, normas o acuerdos", lenses["liberal"])

    def test_classifies_africa_and_transregional_topics_without_forcing_a_region(self):
        african_story = (
            "Nigeria y la Unión Africana coordinan ayuda humanitaria ante una crisis de seguridad."
        )
        global_story = (
            "Los BRICS debaten la multipolaridad y una reforma del orden internacional."
        )

        self.assertEqual(update_news._region_confidence(african_story)[0], "africa")
        self.assertEqual(update_news.classify_region(global_story)[0], "global")
        self.assertIn("Salud y medicamentos", update_news._geopolitical_categories(
            "El suministro internacional de medicamentos esenciales enfrenta restricciones."
        ))
        self.assertIn("Armamentos y control de armas", update_news._geopolitical_categories(
            "La carrera armamentista y el control de armamento dominan el debate."
        ))

    def test_china_region_alias_alone_does_not_make_a_story_geopolitical(self):
        story = "Pekín inaugura un festival de cine y un restaurante chino."

        self.assertFalse(update_news.is_geopolitical(story))

    def test_classifies_guatemala_and_panama_as_latin_america_not_china(self):
        story = (
            "La UNESCO reconoce recados mayas y cocina china, además de tradiciones de Guatemala y Panamá."
        )

        self.assertEqual(update_news.classify_region(story)[0], "america-latina")
        self.assertEqual(update_news._region_confidence(story), ("america-latina", 4, True))

    def test_corrects_only_objectively_misclassified_legacy_region(self):
        article = {
            "slug": "unesco-guatemala-panama",
            "title": "UNESCO reconoce recados mayas, cocina china y el Cristo Negro de Esquipulas",
            "excerpt": "Tradiciones de Guatemala y Panamá reciben reconocimiento cultural.",
            "region": "indo-pacifico",
            "region_label": "Indo-Pacífico",
        }

        corrections = update_news._correct_legacy_regions([article])

        self.assertEqual(article["region"], "america-latina")
        self.assertEqual(article["region_label"], "América Latina")
        self.assertEqual(len(corrections), 1)
        self.assertIn("Guatemala y Panamá", corrections[0]["motivo"])

    def test_refreshes_existing_analysis_without_claiming_unregistered_sources(self):
        article = {
            "title": "Japón y China despliegan patrullas aéreas",
            "excerpt": "Ambos países movilizaron aviones de combate cerca de aguas disputadas.",
            "source_name": "BBC Mundo",
            "source_url": "https://example.com/bbc",
            "body": [
                "La cobertura archivada describe las patrullas.",
                "Contraste de cobertura: se encontraron reportes en medios.",
                "Lectura geopolítica provisional: análisis anterior.",
            ],
        }

        refreshed = update_news._refresh_article_analysis(article)
        refreshed_again = update_news._refresh_article_analysis(article)

        self.assertEqual(refreshed["body"], refreshed_again["body"])
        self.assertEqual(refreshed["body"][0], "La cobertura archivada describe las patrullas.")
        self.assertIn("fuente unica", refreshed["body"][-2])
        self.assertIn("Relevancia geopolítica", refreshed["body"][-1])

    def test_article_source_url_fallback_is_used_when_sources_have_no_links(self):
        sources = update_news._article_sources({
            "title": "Titular",
            "source_name": "Fuente principal",
            "source_url": "https://example.org/report",
            "sources": [{"medio": "Medio sin URL"}],
        })

        self.assertEqual(
            [source["url"] for source in sources if source["url"]],
            ["https://example.org/report"],
        )

    def test_groups_reports_about_the_same_event(self):
        reports = [
            {
                "title": "China inicia ejercicios militares cerca de Taiwán",
                "description": "China despliega ejercicios militares en aguas próximas a Taiwán; el Ministerio de Defensa taiwanés alerta.",
                "source_name": "BBC Mundo",
                "link": "https://example.com/bbc",
            },
            {
                "title": "Pekín despliega maniobras navales frente a Taiwán",
                "description": "El Ministerio de Defensa de Taiwán detectó ejercicios militares de China cerca de la isla.",
                "source_name": "DW Español",
                "link": "https://dw.example/dw",
            },
        ]

        groups = update_news._group_feed_items(reports)

        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]), 2)

    def test_keeps_distinct_stories_separate(self):
        reports = [
            {
                "title": "China aumenta aranceles a importaciones de Estados Unidos",
                "description": "La medida afecta a varios productos industriales.",
                "source_name": "BBC Mundo",
                "link": "https://example.com/bbc",
            },
            {
                "title": "China prueba un nuevo misil junto a Taiwán",
                "description": "Las autoridades taiwanesas elevaron su nivel de alerta.",
                "source_name": "DW Español",
                "link": "https://example.com/dw",
            },
        ]

        self.assertEqual(len(update_news._group_feed_items(reports)), 2)

    def test_does_not_merge_matching_headlines_when_reported_years_conflict(self):
        first = {
            "title": "China anuncia ejercicios militares cerca de Taiwán en 2025",
            "description": "Las maniobras se realizan en aguas próximas a la isla.",
            "source_name": "BBC Mundo",
            "link": "https://bbc.example/2025",
        }
        second = {
            "title": "China anuncia ejercicios militares cerca de Taiwán en 2026",
            "description": "Las maniobras se realizan en aguas próximas a la isla.",
            "source_name": "DW Español",
            "link": "https://dw.example/2026",
        }

        self.assertFalse(update_news._same_story(first, second))
        self.assertEqual(len(update_news._group_feed_items([first, second])), 2)

    def test_does_not_merge_similar_headlines_about_different_events(self):
        reports = [
            {
                "title": "China aumenta aranceles a importaciones de Estados Unidos",
                "description": "China aumentó aranceles a productos agrícolas estadounidenses.",
                "source_name": "Reuters",
                "link": "https://www.reuters.com/world/china-tariffs",
            },
            {
                "title": "China prueba un nuevo misil junto a Taiwán",
                "description": "China realizó pruebas de misiles en aguas cercanas a Taiwán.",
                "source_name": "Reuters",
                "link": "https://www.reuters.com/world/china-missile",
            },
        ]

        self.assertEqual(len(update_news._group_feed_items(reports)), 2)

    def test_groups_same_event_reports_with_shared_wire_origin(self):
        reports = [
            {
                "title": "China inicia ejercicios militares cerca de Taiwán",
                "description": "China despliega ejercicios militares en aguas próximas a Taiwán.",
                "source_name": "Reuters",
                "link": "https://www.reuters.com/world/china-taiwan-drills-1",
            },
            {
                "title": "Pekín despliega maniobras navales frente a Taiwán",
                "description": "Reportes de Reuters describen ejercicios militares de China cerca de Taiwán.",
                "source_name": "Medio asociado",
                "link": "https://www.reuters.com/world/china-taiwan-drills-2",
            },
        ]

        groups = update_news._group_feed_items(reports)

        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]), 2)
        self.assertEqual(update_news._shared_agency(reports[0]), "Reuters")
        self.assertEqual(update_news._shared_agency(reports[1]), "Reuters")

    def test_corroboration_requires_verified_independent_origins(self):
        unknown_sources = [
            {
                "url": "https://bbc.example/story",
                "medio": "BBC Mundo",
                "tipo": "medio-secundario",
                "agenciaCompartida": "",
                "independiente": False,
                "independenciaVerificada": False,
            },
            {
                "url": "https://dw.example/story",
                "medio": "DW Español",
                "tipo": "medio-secundario",
                "agenciaCompartida": "",
                "independiente": False,
                "independenciaVerificada": False,
            },
        ]
        self.assertEqual(
            update_news._corroboration_status(unknown_sources)[0],
            "independencia_no_verificada",
        )

        independently_verified = [
            {**source, "independiente": True, "independenciaVerificada": True}
            for source in unknown_sources
        ]
        self.assertEqual(
            update_news._corroboration_status(independently_verified)[0],
            "independiente",
        )

    def test_records_distinct_source_headlines_as_attributed_encodings(self):
        group = [
            {
                "title": "China inicia ejercicios militares cerca de Taiwán",
                "description": "China anuncia maniobras navales.",
                "source_name": "Medio A",
                "link": "https://a.example/story",
            },
            {
                "title": "Taiwán alerta tras maniobras navales de Pekín",
                "description": "Taiwán informa de ejercicios militares chinos.",
                "source_name": "Medio B",
                "link": "https://b.example/story",
            },
        ]

        perspectives = update_news._distinct_perspectives(group)

        self.assertEqual([item["label"] for item in perspectives], ["Perspectiva A", "Perspectiva B"])
        self.assertEqual([item["medio"] for item in perspectives], ["Medio A", "Medio B"])

    def test_fetches_all_feeds_before_limiting_new_articles(self):
        publication_date = format_datetime(datetime.now(timezone.utc))

        def fake_urlopen(request, timeout):
            source_index = next(
                index for index, (_, url) in enumerate(update_news.RSS_FEEDS)
                if request.full_url == url
            )
            xml = f"""<rss><channel><item>
              <title>China inicia ejercicios militares cerca de Taiwán</title>
              <description>Las maniobras se realizan en aguas próximas a la isla.</description>
              <link>https://source{source_index}.example/noticia</link>
              <pubDate>{publication_date}</pubDate>
            </item></channel></rss>"""
            return BytesIO(xml.encode("utf-8"))

        with patch("scripts.update_news.urllib.request.urlopen", side_effect=fake_urlopen) as urlopen:
            articles = update_news.fetch_rss_news([], max_new=1)

        self.assertEqual(urlopen.call_count, len(update_news.RSS_FEEDS))
        self.assertEqual(len(articles), 1)
        self.assertEqual(len(articles[0]["sources"]), len(update_news.RSS_FEEDS))
        self.assertEqual(articles[0]["nivel_triangulacion"], "Alto")
        self.assertEqual(articles[0]["editorial_schema_version"], 2)

    def test_requires_dates_and_independent_geographies_for_feed_corroboration(self):
        reports = [
            {
                "title": "China inicia ejercicios militares cerca de Taiwán",
                "description": "Las maniobras se realizan en aguas próximas a la isla.",
                "source_name": "BBC Mundo",
                "link": "https://bbc.example/noticia",
                "source_country": "GB",
                "publisher_id": "bbc",
                "published_at": update_news._parse_published_at("Wed, 11 Feb 2026 10:00:00 +0000"),
                "source_type": "medio-secundario",
            },
            {
                "title": "Taiwán alerta por maniobras militares de China",
                "description": "Los ejercicios comenzaron cerca de la isla.",
                "source_name": "DW Español",
                "link": "https://dw.example/noticia",
                "source_country": "DE",
                "publisher_id": "dw",
                "published_at": update_news._parse_published_at("Wed, 11 Feb 2026 12:00:00 +0000"),
                "source_type": "medio-secundario",
            },
        ]

        approved, level, _ = update_news._assess_group_triangulation(reports)

        self.assertTrue(approved)
        self.assertEqual(level, "Alto")

        reports[1]["published_at"] = None
        approved, level, explanation = update_news._assess_group_triangulation(reports)

        self.assertFalse(approved)
        self.assertEqual(level, "Bajo")
        self.assertIn("Faltan fechas", explanation)

    def test_does_not_count_shared_news_agency_as_independent_corroboration(self):
        reports = [
            {
                "title": "China inicia ejercicios militares cerca de Taiwán",
                "description": "Las maniobras se realizan en aguas próximas a la isla.",
                "source_name": "BBC Mundo",
                "link": "https://bbc.example/noticia",
                "source_country": "GB",
                "publisher_id": "bbc",
                "published_at": update_news._parse_published_at("Wed, 11 Feb 2026 10:00:00 +0000"),
                "agenciaCompartida": "Reuters",
                "source_type": "medio-secundario",
            },
            {
                "title": "Taiwán alerta por maniobras militares de China",
                "description": "Los ejercicios comenzaron cerca de la isla.",
                "source_name": "DW Español",
                "link": "https://dw.example/noticia",
                "source_country": "DE",
                "publisher_id": "dw",
                "published_at": update_news._parse_published_at("Wed, 11 Feb 2026 12:00:00 +0000"),
                "agenciaCompartida": "Reuters",
                "source_type": "medio-secundario",
            },
        ]

        approved, _, explanation = update_news._assess_group_triangulation(reports)

        self.assertFalse(approved)
        self.assertIn("origen", explanation)

    def test_triangulation_requires_a_different_country_and_maximum_48_hours(self):
        publication_date = update_news._parse_published_at(
            "Wed, 11 Feb 2026 10:00:00 +0000"
        )
        reports = [
            {
                "title": "China inicia ejercicios militares cerca de Taiwán",
                "description": "Las maniobras se realizan en aguas próximas a la isla.",
                "source_name": "BBC Mundo",
                "link": "https://bbc.example/noticia",
                "source_country": "GB",
                "publisher_id": "bbc",
                "published_at": publication_date,
                "source_type": "medio-secundario",
            },
            {
                "title": "Taiwán alerta por maniobras militares de China",
                "description": "Los ejercicios comenzaron cerca de la isla.",
                "source_name": "DW Español",
                "link": "https://dw.example/noticia",
                "source_country": "DE",
                "publisher_id": "dw",
                "published_at": publication_date + timedelta(hours=48),
                "source_type": "medio-secundario",
            },
        ]

        approved, _, _ = update_news._assess_group_triangulation(reports)
        self.assertTrue(approved)

        reports[1]["source_country"] = "GB"
        approved, level, explanation = update_news._assess_group_triangulation(reports)
        self.assertTrue(approved)
        self.assertEqual(level, "Medio")
        self.assertIn("revisión editorial", explanation)

        reports[1]["source_country"] = None
        approved, _, _ = update_news._assess_group_triangulation(reports)
        self.assertFalse(approved)

        reports[1]["source_country"] = "DE"
        reports[1]["published_at"] = publication_date + timedelta(hours=48, seconds=1)
        approved, _, explanation = update_news._assess_group_triangulation(reports)
        self.assertFalse(approved)
        self.assertIn("48 horas", explanation)

    def test_primary_source_must_match_the_same_story_and_time_window(self):
        media = {
            "title": "ONU anuncia acuerdo de cese al fuego en Ucrania tras negociaciones con Rusia",
            "description": "El acuerdo fue anunciado tras negociaciones entre Rusia y Ucrania.",
            "source_name": "BBC Mundo",
            "link": "https://bbc.example/ceasefire",
            "source_country": "GB",
            "publisher_id": "bbc",
            "published_at": update_news._parse_published_at(
                "Wed, 11 Feb 2026 10:00:00 +0000"
            ),
            "source_type": "medio-secundario",
        }
        official = {
            "title": "Comunicado de la ONU sobre el acuerdo de cese al fuego en Ucrania",
            "description": "La ONU informa sobre el acuerdo entre Rusia y Ucrania.",
            "source_name": "ONU Comunicados",
            "link": "https://press.un.org/ceasefire",
            "publisher_id": "un-press",
            "published_at": update_news._parse_published_at(
                "Wed, 11 Feb 2026 12:00:00 +0000"
            ),
            "source_type": "comunicado-oficial",
        }

        approved, _, _ = update_news._assess_group_triangulation([media, official])
        self.assertTrue(approved)

        official["title"] = "La ONU publica un informe de derechos humanos en Ucrania"
        official["description"] = "El informe describe observaciones sobre derechos humanos."
        approved, _, _ = update_news._assess_group_triangulation([media, official])
        self.assertFalse(approved)

    def test_does_not_publish_a_story_found_in_only_one_feed(self):
        first_feed_url = update_news.RSS_FEEDS[0][1]

        def fake_urlopen(request, timeout):
            if request.full_url != first_feed_url:
                return BytesIO(b"<rss><channel /></rss>")
            xml = """<rss><channel><item>
              <title>China inicia ejercicios militares cerca de Taiwán</title>
              <description>Las maniobras se realizan en aguas próximas a la isla.</description>
              <link>https://source.example/noticia</link>
            </item></channel></rss>"""
            return BytesIO(xml.encode("utf-8"))

        report = {}
        with patch("scripts.update_news.urllib.request.urlopen", side_effect=fake_urlopen):
            articles = update_news.fetch_rss_news([], max_new=1, report=report)

        self.assertEqual(articles, [])
        self.assertEqual(len(report["single_source_groups"]), 1)

    def test_does_not_republish_an_event_already_in_the_archive(self):
        existing = [{
            "slug": "existing-taiwan-event",
            "title": "China inicia ejercicios militares cerca de Taiwán",
            "excerpt": "China despliega ejercicios militares en aguas próximas a Taiwán.",
        }]

        def fake_urlopen(request, timeout):
            source_index = next(
                index for index, (_, url) in enumerate(update_news.RSS_FEEDS)
                if request.full_url == url
            )
            xml = f"""<rss><channel><item>
              <title>Pekín despliega maniobras navales frente a Taiwán</title>
              <description>China despliega ejercicios militares en aguas próximas a Taiwán; el Ministerio de Defensa taiwanés alerta.</description>
              <link>https://source{source_index}.example/noticia</link>
            </item></channel></rss>"""
            return BytesIO(xml.encode("utf-8"))

        report = {}
        with patch("scripts.update_news.urllib.request.urlopen", side_effect=fake_urlopen):
            articles = update_news.fetch_rss_news(existing, max_new=1, report=report)

        self.assertEqual(articles, [])
        self.assertTrue(any(
            "China inicia ejercicios militares" in item["motivo"]
            for item in report["duplicates_existing"]
        ))

    def test_article_includes_sources_analysis_and_rendered_links(self):
        reports = [
            {
                "title": "China inicia ejercicios militares cerca de Taiwán",
                "description": "Las maniobras se realizan en aguas próximas a la isla.",
                "source_name": "BBC Mundo",
                "link": "https://example.com/bbc",
            },
            {
                "title": "Taiwán alerta por maniobras militares de China",
                "description": "Los ejercicios comenzaron cerca de la isla.",
                "source_name": "DW Español",
                "link": "https://example.com/dw",
            },
        ]
        article = update_news._build_story_article(reports, "2026-01-01")

        self.assertEqual([source["medio"] for source in article["sources"]], ["BBC Mundo", "DW Español"])
        self.assertEqual(article["editorial_schema_version"], 2)
        self.assertTrue(article["id"])
        self.assertEqual(article["region_principal"], article["region_label"])
        self.assertIn("China", article["actores_clave"])
        self.assertEqual(article["corroboration_status"], "multiples_enlaces_mismo_origen")
        self.assertTrue({
            "url", "medio", "tipo", "agenciaCompartida", "independiente"
        }.issubset(article["sources"][0]))
        self.assertIn("Corroboración:", article["body"][1])
        self.assertIn("Triangulación:", article["body"][2])
        self.assertIn("Relevancia geopolítica", article["body"][3])
        self.assertIn("Sin evidencia suficiente para esta lente", article["analysis_lenses"]["liberal"])
        self.assertIn("sintesis", article["analysis_lenses"])

        with tempfile.TemporaryDirectory() as output_dir:
            with patch.object(update_news, "ARTICLES_DIR", Path(output_dir)):
                update_news.build_article_pages([article])
            page = (Path(output_dir) / f"{article['slug']}.html").read_text(encoding="utf-8")

        self.assertIn('href="https://example.com/bbc"', page)
        self.assertIn('href="https://example.com/dw"', page)
        self.assertIn("Dos lentes de análisis", page)
        self.assertIn("Razón de selección", page)
        self.assertIn("Guía editorial", page)
        self.assertIn("Relevancia geopolítica", page)

    def test_preserves_existing_article_html_during_daily_build(self):
        article = {
            "slug": "existing-article",
            "title": "Artículo archivado",
            "excerpt": "Texto existente",
            "region": "europa-eurasia",
            "region_label": "Europa y Eurasia",
            "date": "2026-01-01",
            "read_time": "3 min",
            "body": ["No modificar"],
        }

        with tempfile.TemporaryDirectory() as output_dir:
            article_path = Path(output_dir) / "existing-article.html"
            article_path.write_text("página histórica sin cambios", encoding="utf-8")
            with patch.object(update_news, "ARTICLES_DIR", Path(output_dir)):
                update_news.build_article_pages([article])
            self.assertEqual(article_path.read_text(encoding="utf-8"), "página histórica sin cambios")

    def test_rss_feeds_cover_at_least_thirty_regional_and_major_outlets(self):
        self.assertGreaterEqual(len(update_news.RSS_FEEDS), 30)
        names = [name for name, _ in update_news.RSS_FEEDS]
        urls = [url for _, url in update_news.RSS_FEEDS]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(urls), len(set(urls)))

        joined = " ".join(names).lower()
        for required in ("reuters", "cnn", "el tiempo", "afp", "efe", "new york times", "el espectador"):
            self.assertIn(required, joined)

        regions = set()
        for name, url in update_news.RSS_FEEDS:
            self.assertTrue(url.startswith("http"))
            self.assertIn(name, update_news.FEED_PROFILES)
            profile = update_news.FEED_PROFILES[name]
            self.assertIn("region", profile)
            self.assertIn("publisher", profile)
            regions.add(profile["region"])

        for expected_region in ("Europa", "América del Norte", "América Latina", "Asia-Pacífico", "Oriente Medio", "África"):
            self.assertIn(expected_region, regions)

    def test_word_boundaries_prevent_false_middle_east_match_on_spanish_verbs(self):
        for verb_sentence in (
            "Los votantes decidiran en noviembre sobre la reforma tributaria local.",
            "Las autoridades retiran un proyecto municipal de transporte.",
            "Los gastos municipales aumentaron por obras locales en la alcaldía.",
            "La asunción de mando busca una economía sana y una victoria electoral en los lagos locales.",
        ):
            with self.subTest(sentence=verb_sentence):
                region, score, clear = update_news._region_confidence(verb_sentence)
                self.assertIsNone(region)
                self.assertEqual(score, 0)
                self.assertFalse(clear)

    def test_classifies_cuba_airspace_incursion_in_latin_america_and_extracts_cuba(self):
        headlines = [
            "Cuba denuncia una violación de su espacio aéreo tras el sobrevuelo de una avioneta sobre La Habana",
            "Cuba denuncia una incursión aérea sobre La Habana y advierte que no dejará impune la provocación",
            "Reportan sobrevuelo de avión en inmediaciones de La Habana, Cuba: presidente Miguel Díaz-Canel lo calificó como una 'violación del espacio aéreo'",
            "Jet drops leaflets over Havana that call for free elections in Cuba",
        ]
        for headline in headlines:
            with self.subTest(headline=headline):
                self.assertTrue(update_news.is_geopolitical(headline))
                region, score, clear = update_news._region_confidence(headline)
                self.assertEqual(region, "america-latina")
                self.assertGreaterEqual(score, 2)
                self.assertTrue(clear)
                self.assertIn("Cuba", update_news._extract_key_actors(headline))

        reports = [
            {
                "title": headlines[0],
                "description": "Autoridades cubanas informaron del sobrevuelo no autorizado sobre La Habana.",
                "source_name": "Agencia EFE",
                "link": "https://efe.example/cuba-espacio-aereo",
            },
            {
                "title": headlines[2],
                "description": "El gobierno de Cuba denunció la violación del espacio aéreo sobre La Habana.",
                "source_name": "CNN en Español",
                "link": "https://cnnespanol.example/cuba-la-habana",
            },
        ]
        groups = update_news._group_feed_items(reports)
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]), 2)

    def test_includes_all_oceania_sovereign_states_in_indo_pacifico(self):
        oceania_countries = [
            "Australia",
            "Nueva Zelanda",
            "Papúa Nueva Guinea",
            "Fiyi",
            "Islas Salomón",
            "Vanuatu",
            "Samoa",
            "Tonga",
            "Kiribati",
            "Estados Federados de Micronesia",
            "Islas Marshall",
            "Palaos",
            "Nauru",
            "Tuvalu",
            "Nueva Caledonia",
            "Polinesia Francesa",
            "Guam",
        ]
        for country in oceania_countries:
            story = f"{country} firma un acuerdo de seguridad marítima y cooperación regional."
            with self.subTest(country=country):
                self.assertTrue(update_news.is_geopolitical(story))
                region, score, clear = update_news._region_confidence(story)
                self.assertEqual(region, "indo-pacifico")
                self.assertGreaterEqual(score, 1)
                self.assertTrue(clear)

    def test_taxonomy_countries_classify_cleanly_across_all_six_regions(self):
        samples = [
            ("Canadá anuncia una nueva estrategia de defensa aérea con NORAD.", "norteamerica", "Canadá"),
            ("Haití y Jamaica coordinan seguridad fronteriza en el Caribe.", "america-latina", "Haití"),
            ("Chipre refuerza la seguridad energética y las alianzas marítimas.", "europa-eurasia", "Chipre"),
            (
                "Shooting down Russian drones and missiles: Poland threatens intervention in Ukrainian airspace",
                "europa-eurasia",
                "Polonia",
            ),
            ("Omán y Jordania impulsan una negociación diplomática regional.", "oriente-medio", "Omán"),
            ("Marruecos, Egipto y Ruanda amplían acuerdos de defensa y comercio.", "africa", "Ruanda"),
            ("Vietnam e Indonesia refuerzan patrullas navales y cadenas de suministro.", "indo-pacifico", "Vietnam"),
        ]
        for story, expected_region, expected_actor in samples:
            with self.subTest(story=story):
                region, score, clear = update_news._region_confidence(story)
                self.assertEqual(region, expected_region)
                self.assertGreaterEqual(score, 1)
                self.assertTrue(clear)
                self.assertIn(expected_actor, update_news._extract_key_actors(story))

    def test_region_tie_without_global_signals_does_not_force_global(self):
        tied_story = "Israel negocia con Estados Unidos una reunión bilateral sobre seguridad."
        region, _, clear = update_news._region_confidence(tied_story)
        self.assertIsNone(region)
        self.assertFalse(clear)

        global_tied_story = (
            "Israel y Estados Unidos debaten la reforma del orden internacional y la gobernanza global."
        )
        region, _, clear = update_news._region_confidence(global_tied_story)
        self.assertEqual(region, "global")
        self.assertTrue(clear)

    def test_daily_review_prints_failed_feed_name_instead_of_sin_titular(self):
        report = {
            "feeds_read": ["BBC Mundo"],
            "feed_failures": [{"medio": "CNN World", "error": "HTTP Error 404: Not Found"}],
            "ingested": 10,
            "added": [],
            "pending_corroboration": [],
            "duplicate_groups": [],
            "single_source_groups": [],
            "excluded_non_geopolitical": [],
            "excluded_region_unclear": [],
            "duplicates_existing": [],
            "coverage_gaps": {"regions": [], "categories": []},
            "key_candidates": [],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(update_news, "ROOT", Path(tmpdir)):
                path = update_news._write_daily_review("2026-12-04", report, [])
                content = path.read_text(encoding="utf-8")

        self.assertIn("**CNN World** — HTTP Error 404: Not Found", content)
        self.assertNotIn("**Sin titular** — HTTP Error 404", content)

    def test_fetch_rss_rejects_oversized_feed_payload(self):
        first_feed_name, first_feed_url = update_news.RSS_FEEDS[0]
        oversized = b"<rss>" + (b"a" * (update_news.MAX_FEED_BYTES + 100)) + b"</rss>"

        def fake_urlopen(request, timeout):
            if request.full_url == first_feed_url:
                return BytesIO(oversized)
            return BytesIO(b"<rss><channel /></rss>")

        report = {}
        with patch("scripts.update_news.urllib.request.urlopen", side_effect=fake_urlopen):
            articles = update_news.fetch_rss_news([], max_new=1, report=report)

        self.assertEqual(articles, [])
        self.assertTrue(any(
            failure["medio"] == first_feed_name and "límite" in failure["error"]
            for failure in report["feed_failures"]
        ))

    def test_build_index_does_not_duplicate_briefs_in_recent_grid(self):
        sample_articles = [
            {
                "slug": f"article-{i}",
                "title": f"Titular {i}",
                "excerpt": f"Resumen {i}",
                "region": "europa-eurasia",
                "region_label": "Europa y Eurasia",
                "date": "2026-12-04",
                "read_time": "3 min",
                "source_name": "EJE GLOBAL",
            }
            for i in range(12)
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.object(update_news, "ROOT", Path(tmpdir)):
                update_news.build_index(sample_articles)
                html_out = (Path(tmpdir) / "index.html").read_text(encoding="utf-8")

        briefs_section = html_out.split("Últimos despachos", 1)[1].split("Cobertura reciente", 1)[0]
        grid_section = html_out.split("Cobertura reciente", 1)[1]
        self.assertIn("article-1.html", briefs_section)
        self.assertNotIn("article-1.html", grid_section)
        self.assertIn("article-5.html", grid_section)

    def test_sync_navigation_chrome_updates_only_nav_preserving_body(self):
        article = {
            "slug": "legacy-nav-article",
            "region": "europa-eurasia",
        }
        old_html = (
            '<!DOCTYPE html><html><body>'
            '<nav class="nav-bar" id="main-nav" aria-label="Secciones principales">'
            '<a href="../index.html">Portada</a>'
            '</nav>'
            '<main><article><p>Contenido histórico intacto.</p></article></main>'
            '</body></html>'
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            art_path = Path(tmpdir) / "legacy-nav-article.html"
            art_path.write_text(old_html, encoding="utf-8")
            with patch.object(update_news, "ARTICLES_DIR", Path(tmpdir)):
                updated = update_news.sync_navigation_chrome([article])
            new_html = art_path.read_text(encoding="utf-8")

        self.assertEqual(updated, 1)
        self.assertIn("../regiones/africa.html", new_html)
        self.assertIn("../regiones/global.html", new_html)
        self.assertIn("<p>Contenido histórico intacto.</p>", new_html)

    def test_indexed_entity_and_region_matching_is_exact_and_fast(self):
        import time

        samples = [
            "Estados Unidos y Corea del Sur acuerdan maniobras navales cerca del estrecho de Taiwán en 2026.",
            "EE.UU. sanciona a empresas de semiconductores vinculadas con China y Rusia.",
            "Etiopía y Sudán del Sur negocian acceso portuario en el Mar Rojo junto a Egipto.",
            "La Unión Europea evalúa respuesta comercial frente a aranceles en América Latina y Canadá.",
        ]
        for text in samples:
            norm = update_news._CUISINE_CHINA_RE.sub(" ", update_news._normalize_text(text))
            expected_entities = {
                canonical
                for canonical, aliases in update_news.EVENT_ENTITY_ALIASES.items()
                if any(
                    update_news._compiled_keyword_pattern(alias, exact=True).search(norm)
                    for alias in aliases
                )
            }
            expected_entities.update(
                f"year:{year}" for year in update_news._YEAR_TOKEN_RE.findall(norm)
            )
            self.assertEqual(update_news._extract_event_entities(text), expected_entities)

            expected_scores = {
                region: sum(
                    1
                    for kw in kws
                    if update_news._contains_keyword(norm, kw, exact=True)
                )
                for region, kws in update_news.REGION_KEYWORDS.items()
            }
            self.assertEqual(update_news._score_regions_normalized(norm), expected_scores)

        stories = [{"title": s, "description": s} for s in samples * 5]
        start = time.perf_counter()
        for first in stories:
            for second in stories:
                update_news._same_story(first, second)
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 1.0)

    def test_lookback_window_google_news_when_and_stale_filtering(self):
        ref_now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)

        # 1 día sin actualizar -> ventana mínima de 3 días, tope diario base (45)
        self.assertEqual(
            update_news._compute_lookback_window([{"date": "2026-12-08"}], now=ref_now),
            (1, 3, update_news.DEFAULT_DAILY_MAX_NEW),
        )
        # 3 días sin actualizar -> ventana de 5 días (3 + 2 margen), tope escalado al máximo (100)
        self.assertEqual(
            update_news._compute_lookback_window([{"date": "2026-12-05"}], now=ref_now),
            (3, 5, update_news.MAX_CATCHUP_NEW),
        )
        # Override explícito --days 7
        self.assertEqual(
            update_news._compute_lookback_window([{"date": "2026-12-08"}], now=ref_now, override_days=7),
            (7, 9, update_news.MAX_CATCHUP_NEW),
        )

        # Inyección when:Xd en Google News (con paréntesis cuando hay OR) y sin tocar otros feeds
        reuters_url = "https://news.google.com/rss/search?q=site:reuters.com+world+geopolitics&hl=en-US&gl=US&ceid=US:en"
        afp_url = "https://news.google.com/rss/search?q=AFP+geopolitics+OR+diplomacy&hl=en-US&gl=US&ceid=US:en"
        bbc_url = "https://feeds.bbci.co.uk/mundo/internacional/rss.xml"
        self.assertEqual(
            update_news._apply_google_news_window(reuters_url, 5),
            "https://news.google.com/rss/search?q=site:reuters.com+world+geopolitics+when:5d&hl=en-US&gl=US&ceid=US:en",
        )
        self.assertEqual(
            update_news._apply_google_news_window(afp_url, 5),
            "https://news.google.com/rss/search?q=(AFP+geopolitics+OR+diplomacy)+when:5d&hl=en-US&gl=US&ceid=US:en",
        )
        # Idempotente si ya trae when:
        already_windowed = update_news._apply_google_news_window(reuters_url, 5)
        self.assertEqual(update_news._apply_google_news_window(already_windowed, 5), already_windowed)
        # Otros feeds permanecen intactos
        self.assertEqual(update_news._apply_google_news_window(bbc_url, 5), bbc_url)

        # Filtrado de ítems RSS antiguos fuera de lookback_days (bloquea 2016/2020 y acepta recientes)
        recent_pub = format_datetime(datetime.now(timezone.utc) - timedelta(hours=4))
        stale_pub = format_datetime(datetime(2020, 9, 9, 0, 1, tzinfo=timezone.utc))
        feeds = [
            ("OMS Noticias", "https://who.example/rss"),
            ("BBC World", "https://bbc.example/rss"),
            ("The Guardian World", "https://guardian.example/rss"),
        ]
        xml_by_url = {
            "https://who.example/rss": f"""<rss><channel><item>
              <title>COVID-19 could reverse decades of progress toward eliminating preventable child deaths</title>
              <description>WHO warns pandemic threatens global health systems.</description>
              <link>https://who.example/2020-covid</link>
              <pubDate>{stale_pub}</pubDate>
            </item></channel></rss>""",
            "https://bbc.example/rss": f"""<rss><channel><item>
              <title>Poland and NATO coordinate air defense over Ukrainian border</title>
              <description>Allied defense ministers review NATO radar posture near Ukraine.</description>
              <link>https://bbc.example/nato-poland</link>
              <pubDate>{recent_pub}</pubDate>
            </item></channel></rss>""",
            "https://guardian.example/rss": f"""<rss><channel><item>
              <title>NATO and Poland expand air defense coordination near Ukraine</title>
              <description>European allies reinforce military radar systems along the Polish border.</description>
              <link>https://guardian.example/nato-poland</link>
              <pubDate>{recent_pub}</pubDate>
            </item></channel></rss>""",
        }

        def fake_urlopen(req, timeout):
            return BytesIO(xml_by_url[req.full_url].encode("utf-8"))

        report = {}
        with patch.object(update_news, "RSS_FEEDS", feeds), patch(
            "scripts.update_news.urllib.request.urlopen", side_effect=fake_urlopen
        ):
            added = update_news.fetch_rss_news([], max_new=5, report=report, lookback_days=5)

        self.assertEqual(len(added), 1)
        self.assertIn("Poland", added[0]["title"])
        self.assertEqual(report["lookback_days"], 5)
        self.assertEqual(len(report["excluded_stale"]), 1)
        self.assertIn("COVID-19", report["excluded_stale"][0]["titular"])

    def test_multilingual_feeds_cross_language_contrast_and_spanish_priority(self):
        # 1. Cobertura ampliada en español y al menos un feed por cada idioma internacional relevante
        langs = {
            update_news.FEED_PROFILES[name]["language"]
            for name, _ in update_news.RSS_FEEDS
        }
        es_count = sum(
            1
            for name, _ in update_news.RSS_FEEDS
            if update_news.FEED_PROFILES[name]["language"] == "es"
        )
        self.assertGreaterEqual(es_count, 25)
        for required_lang in ("es", "en", "fr", "de", "pt", "it", "ar", "ru", "uk", "zh", "ja", "ko", "tr", "fa", "hi"):
            self.assertIn(required_lang, langs)

        # 2. Regresión contra falsos duplicados entre nota larga en español y stub corto archivado
        ecuador_un = {
            "title": "La ONU pide a Ecuador restituir los derechos políticos de Rafael Correa y revisar su condena",
            "description": "Un comité de derechos humanos de Naciones Unidas revisó la condena de hace años y los últimos fallos en Ecuador.",
            "source_name": "France 24 Español",
        }
        archived_body_temp = {
            "slug": "2026-12-03-temperatura-corporal",
            "title": "¿Por qué la temperatura corporal de los humanos se ha reducido en los últimos 150 años?",
            "original_language": "es",
        }
        self.assertFalse(update_news._same_story(ecuador_un, archived_body_temp))

        # 3. Mismo acontecimiento en español, inglés, francés y árabe:
        #    todos se publican para contraste, priorizando español primero;
        #    pero un duplicado en el mismo idioma (inglés) sí se bloquea.
        pub_date = format_datetime(datetime.now(timezone.utc) - timedelta(hours=2))
        feeds = [
            ("BBC Mundo", "https://bbc-es.example/rss"),
            ("DW Español", "https://dw-es.example/rss"),
            ("BBC World", "https://bbc-en.example/rss"),
            ("The Guardian World", "https://guardian-en.example/rss"),
            ("France 24 Français", "https://f24-fr.example/rss"),
            ("BBC Afrique", "https://bbc-fr.example/rss"),
            ("Al Jazeera Arabic", "https://aj-ar.example/rss"),
            ("BBC Arabic", "https://bbc-ar.example/rss"),
        ]
        xml_by_url = {
            "https://bbc-es.example/rss": f"""<rss><channel><item>
              <title>El Parlamento de Israel aprueba nuevo gobierno liderado por Eisenkot tras caída de Netanyahu</title>
              <description>La coalición de gobierno en Israel reemplaza a Netanyahu tras una votación parlamentaria clave en Oriente Medio.</description>
              <link>https://bbc-es.example/israel</link>
              <pubDate>{pub_date}</pubDate>
            </item></channel></rss>""",
            "https://dw-es.example/rss": f"""<rss><channel><item>
              <title>Israel aprueba nuevo gobierno encabezado por Eisenkot y pone fin a la era Netanyahu</title>
              <description>El Parlamento de Israel confirma la coalición de gobierno de Eisenkot tras la derrota de Netanyahu.</description>
              <link>https://dw-es.example/israel</link>
              <pubDate>{pub_date}</pubDate>
            </item></channel></rss>""",
            "https://bbc-en.example/rss": f"""<rss><channel><item>
              <title>Israel parliament approves new coalition government led by Eisenkot after Netanyahu ouster</title>
              <description>Israeli lawmakers backed Eisenkot new coalition government in Jerusalem ending Netanyahu tenure.</description>
              <link>https://bbc-en.example/israel</link>
              <pubDate>{pub_date}</pubDate>
            </item></channel></rss>""",
            "https://guardian-en.example/rss": f"""<rss><channel><item>
              <title>Israeli parliament backs Eisenkot coalition government ending Netanyahu era</title>
              <description>Lawmakers in Israel approved the new coalition government led by Eisenkot after Netanyahu lost support.</description>
              <link>https://guardian-en.example/israel</link>
              <pubDate>{pub_date}</pubDate>
            </item></channel></rss>""",
            "https://f24-fr.example/rss": f"""<rss><channel><item>
              <title>Israël: Gadi Eisenkot est investi Premier ministre par la Knesset après Netanyahu</title>
              <description>Le parlement d'Israël approuve le nouveau gouvernement de coalition de Gadi Eisenkot face à Netanyahu.</description>
              <link>https://f24-fr.example/israel</link>
              <pubDate>{pub_date}</pubDate>
            </item></channel></rss>""",
            "https://bbc-fr.example/rss": f"""<rss><channel><item>
              <title>Gadi Eisenkot devient Premier ministre d'Israël après le vote de la Knesset contre Netanyahu</title>
              <description>Le nouveau gouvernement de coalition d'Israël mené par Gadi Eisenkot remplace Netanyahu.</description>
              <link>https://bbc-fr.example/israel</link>
              <pubDate>{pub_date}</pubDate>
            </item></channel></rss>""",
            "https://aj-ar.example/rss": f"""<rss><channel><item>
              <title>الكنيست الإسرائيلي يمنح الثقة لحكومة غادي آيزنكوت الجديدة بعد نتنياهو</title>
              <description>صادق البرلمان في إسرائيل على حكومة غادي آيزنكوت الجديدة لتنهي حكم نتنياهو.</description>
              <link>https://aj-ar.example/israel</link>
              <pubDate>{pub_date}</pubDate>
            </item></channel></rss>""",
            "https://bbc-ar.example/rss": f"""<rss><channel><item>
              <title>غادي آيزنكوت يتولى رئاسة حكومة إسرائيل الجديدة بعد تصويت الكنيست وإقصاء نتنياهو</title>
              <description>حكومة غادي آيزنكوت الجديدة في إسرائيل تنال ثقة الكنيست وتنهي ولاية نتنياهو.</description>
              <link>https://bbc-ar.example/israel</link>
              <pubDate>{pub_date}</pubDate>
            </item></channel></rss>""",
        }

        def fake_urlopen(req, timeout):
            return BytesIO(xml_by_url[req.full_url].encode("utf-8"))

        # Ya existe una ficha previa en inglés sobre un tema distinto, y otra en alemán sobre Israel:
        # la ficha existente en alemán NO debe bloquear español, inglés, francés ni árabe.
        existing = [
            {
                "slug": "2026-12-09-israels-neue-regierung-eisenkot",
                "title": "Israels neue Regierung unter Eisenkot ersetzt Netanyahu",
                "original_language": "de",
                "route_to_global": True,
            }
        ]
        report = {}
        with patch.object(update_news, "RSS_FEEDS", feeds), patch(
            "scripts.update_news.urllib.request.urlopen", side_effect=fake_urlopen
        ):
            added = update_news.fetch_rss_news(existing, max_new=10, report=report, lookback_days=4)

        self.assertEqual(len(added), 4)
        # Prioridad estricta al español primero
        self.assertEqual(added[0]["original_language"], "es")
        self.assertFalse(added[0]["route_to_global"])
        # Coexistencia de inglés, francés y árabe en Agenda Global como referencia de contraste
        foreign_langs = {item["original_language"] for item in added[1:]}
        self.assertEqual(foreign_langs, {"en", "fr", "ar"})
        self.assertTrue(all(item["route_to_global"] for item in added[1:]))
        ar_item = next(item for item in added if item["original_language"] == "ar")
        self.assertEqual(ar_item["region"], "oriente-medio")
        self.assertIn("-ar-", ar_item["slug"])

    def test_rss_feed_headers_https_and_bom_tolerance(self):
        for name, url in update_news.RSS_FEEDS:
            self.assertTrue(
                url.startswith("https://"),
                f"El feed {name} debe usar HTTPS: {url}",
            )

        cbc_headers = update_news._feed_request_headers("https://www.cbc.ca/webfeed/rss/rss-world")
        self.assertEqual(cbc_headers["User-Agent"], update_news.FEED_BROWSER_USER_AGENT)
        self.assertIn("application/rss+xml", cbc_headers["Accept"])

        default_headers = update_news._feed_request_headers("https://feeds.bbci.co.uk/mundo/internacional/rss.xml")
        self.assertEqual(default_headers["User-Agent"], update_news.FEED_BOT_USER_AGENT)

        bom_xml = b"\xef\xbb\xbf  \n<rss><channel></channel></rss>"
        report = {}
        with patch.object(update_news, "RSS_FEEDS", [("ONU Noticias", "https://news.un.org/feed/test.xml")]), patch(
            "scripts.update_news.urllib.request.urlopen",
            return_value=BytesIO(bom_xml),
        ):
            update_news.fetch_rss_news([], max_new=1, report=report)
        self.assertEqual(report["feeds_read"], ["ONU Noticias"])
        self.assertEqual(report["feed_failures"], [])

    def test_non_latin_slug_transliteration_and_numeric_guard(self):
        ru_slug = update_news._build_article_slug(
            "2026-12-12",
            "Гади Айзенкот стал новым премьером Израиля",
            "ru",
        )
        self.assertTrue(ru_slug.startswith("2026-12-12-ru-gadi-ayzenkot-stal-novym"))

        uk_slug = update_news._build_article_slug(
            "2026-12-12",
            "Трамп поговорив із Путіним та Зеленським",
            "uk",
        )
        self.assertTrue(uk_slug.startswith("2026-12-12-uk-tramp-pogovoriv-iz-putinim"))

        ar_slug = update_news._build_article_slug(
            "2026-12-12",
            "آيزنكوت رئيسا للحكومة الإسرائيلية",
            "ar",
        )
        self.assertTrue(ar_slug.startswith("2026-12-12-ar-ayznkwt-ryysa"))

        ko_slug = update_news._build_article_slug(
            "2026-12-12",
            "트럼프 푸틴 휴전 동의",
            "ko",
        )
        self.assertTrue(ko_slug.startswith("2026-12-12-ko-teureompeu-putin"))

        tr_slug = update_news._build_article_slug(
            "2026-12-12",
            "Türkiye'nin S-400 hava savunma sistemini satın almayı değerlendiriyor",
            "tr",
        )
        self.assertIn("satin-almayi", tr_slug)

        # Titulares en chino/cjk con solo un número o sigla no deben generar slugs desnudos como 2026-12-12-2
        zh_num_slug = update_news._build_article_slug(
            "2026-12-12",
            "美迈阿密G20峰会：习近平出席、普京缺席",
            "zh",
        )
        self.assertTrue(zh_num_slug.startswith("2026-12-12-zh-g20-"))
        self.assertNotEqual(zh_num_slug, "2026-12-12-g20")

        zh_digit_slug = update_news._build_article_slug(
            "2026-12-12",
            "2022年中东局势分析",
            "zh",
        )
        self.assertTrue(zh_digit_slug.startswith("2026-12-12-zh-"))
        self.assertNotEqual(zh_digit_slug, "2026-12-12-2022")

    def test_rejects_local_police_wildlife_mine_noise_and_classifies_us_cities_to_norteamerica(self):
        local_noise_cases = [
            "La Fiscalía de Brooklyn difunde nuevos videos del asesinato de un chef chino en el metro de Nueva York",
            "Renuncia todo un departamento de Policía en EE. UU. tras agresión con gas pimienta y Taser a una mujer de 70 años",
            "Capturan vivo en India a un tigre de Bengala tras ocho días de búsqueda en un zoológico",
            "Gases tóxicos y derrumbes dificultan el rescate de más de 50 mineros atrapados tras una explosión en India",
        ]
        for text in local_noise_cases:
            with self.subTest(text=text):
                self.assertFalse(update_news.is_geopolitical(text))

        # Coherencia geográfica: Brooklyn / Nueva York con "chef chino" debe mapear a Norteamérica, nunca Indo-Pacífico
        region, _ = update_news.classify_region(
            "La Fiscalía de Brooklyn difunde nuevos videos del asesinato de un chef chino en el metro de Nueva York"
        )
        self.assertEqual(region, "norteamerica")

        # Noticias geopolíticas genuinas siguen pasando
        self.assertTrue(
            update_news.is_geopolitical(
                "La ONU alerta que las víctimas civiles en Ucrania alcanzaron en 2026 su nivel más alto desde la invasión"
            )
        )


if __name__ == "__main__":
    unittest.main()
