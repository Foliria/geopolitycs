from io import BytesIO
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
        self.assertIn("una fuente enlazada", refreshed["body"][-2])
        self.assertIn("Relevancia geopolítica", refreshed["body"][-1])

    def test_groups_reports_about_the_same_event(self):
        reports = [
            {
                "title": "China inicia ejercicios militares cerca de Taiwán",
                "description": "Las maniobras se realizan en aguas próximas a la isla.",
                "source_name": "BBC Mundo",
                "link": "https://example.com/bbc",
            },
            {
                "title": "Taiwán alerta por maniobras militares de China",
                "description": "Los ejercicios comenzaron cerca de la isla y elevan la tensión.",
                "source_name": "DW Español",
                "link": "https://example.com/dw",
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

    def test_fetches_all_feeds_before_limiting_new_articles(self):
        def fake_urlopen(request, timeout):
            source_index = next(
                index for index, (_, url) in enumerate(update_news.RSS_FEEDS)
                if request.full_url == url
            )
            xml = f"""<rss><channel><item>
              <title>China inicia ejercicios militares cerca de Taiwán</title>
              <description>Las maniobras se realizan en aguas próximas a la isla.</description>
              <link>https://source{source_index}.example/noticia</link>
            </item></channel></rss>"""
            return BytesIO(xml.encode("utf-8"))

        with patch("scripts.update_news.urllib.request.urlopen", side_effect=fake_urlopen) as urlopen:
            articles = update_news.fetch_rss_news([], max_new=1)

        self.assertEqual(urlopen.call_count, len(update_news.RSS_FEEDS))
        self.assertEqual(len(articles), 1)
        self.assertEqual(len(articles[0]["sources"]), len(update_news.RSS_FEEDS))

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

        with patch("scripts.update_news.urllib.request.urlopen", side_effect=fake_urlopen):
            articles = update_news.fetch_rss_news([], max_new=1)

        self.assertEqual(articles, [])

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

        self.assertEqual([source["name"] for source in article["sources"]], ["BBC Mundo", "DW Español"])
        self.assertIn("Contraste de cobertura", article["body"][1])
        self.assertIn("Relevancia geopolítica", article["body"][2])

        with tempfile.TemporaryDirectory() as output_dir:
            with patch.object(update_news, "ARTICLES_DIR", Path(output_dir)):
                update_news.build_article_pages([article])
            page = (Path(output_dir) / f"{article['slug']}.html").read_text(encoding="utf-8")

        self.assertIn('href="https://example.com/bbc"', page)
        self.assertIn('href="https://example.com/dw"', page)
        self.assertIn("Relevancia geopolítica", page)


if __name__ == "__main__":
    unittest.main()
