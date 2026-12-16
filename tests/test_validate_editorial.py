import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from uuid import uuid4

from scripts import validate_editorial


class EditorialValidationTests(unittest.TestCase):
    def test_legacy_articles_without_source_urls_remain_valid(self):
        article = {
            "slug": "legacy-story",
            "title": "Ficha histórica",
            "excerpt": "Resumen archivado",
            "region": "europa-eurasia",
            "date": "2026-01-01",
            "body": ["Contenido preservado."],
        }

        self.assertEqual(validate_editorial.validate_articles([article]), [])

    def test_source_url_fallback_is_used_when_sources_have_no_links(self):
        article = {
            "sources": [{"medio": "Medio sin URL"}],
            "source_name": "Fuente principal",
            "source_url": "https://example.org/report",
        }

        self.assertEqual(
            validate_editorial._source_records(article)[-1],
            {"url": "https://example.org/report", "medio": "Fuente principal"},
        )

    def test_new_article_requires_complete_source_and_analysis_fields(self):
        article = {
            "slug": "new-story",
            "title": "Nueva noticia",
            "excerpt": "Lectura editorial",
            "region": "europa-eurasia",
            "date": "2026-01-01",
            "body": ["Contenido."],
            "editorial_schema_version": 1,
            "editorial_review_required": True,
            "selection_reason": "Vínculo internacional explícito.",
            "analysis_lenses": {
                "realista": "Sin evidencia suficiente para esta lente.",
                "liberal": "Sin evidencia suficiente para esta lente.",
                "sintesis": "Interpretación basada en límites conocidos.",
            },
            "sources": [{
                "url": "https://example.org/report",
                "medio": "Medio",
                "tipo": "medio-secundario",
                "agenciaCompartida": "",
                "independiente": False,
            }],
        }

        self.assertEqual(validate_editorial.validate_articles([article]), [])

        article["sources"][0]["tipo"] = "tipo-inventado"
        article["sources"][0]["url"] = "no-es-url"
        errors = validate_editorial.validate_articles([article])
        self.assertTrue(any("tipo de fuente no reconocido" in error for error in errors))
        self.assertTrue(any("URL inválida" in error for error in errors))

    def test_schema_two_requires_structured_metadata_and_validates_publication_dates(self):
        article = {
            "slug": "new-structured-story",
            "title": "China y Taiwán",
            "excerpt": "Lectura editorial",
            "region": "indo-pacifico",
            "date": "2026-02-11",
            "body": ["Contenido."],
            "editorial_schema_version": 2,
            "id": str(uuid4()),
            "fecha_publicacion": "2026-02-11T10:00:00Z",
            "resumen_neutral": None,
            "categoria_geopolitica": ["Conflicto y seguridad"],
            "region_principal": "Indo-Pacífico",
            "actores_clave": ["China", "Taiwán"],
            "nivel_triangulacion": "Alto",
            "editorial_review_required": True,
            "selection_reason": "Vínculo internacional explícito.",
            "analysis_lenses": {
                "realista": "Lectura de intereses estatales.",
                "liberal": "Lectura institucional.",
                "sintesis": "Interpretación con límites.",
            },
            "sources": [{
                "url": "https://example.org/report",
                "medio": "Medio",
                "tipo": "medio-secundario",
                "agenciaCompartida": "",
                "independiente": False,
                "pais_fuente": "GB",
                "region_fuente": "Europa",
                "id_publicador": "bbc",
                "fecha_publicacion": "2026-02-11T10:00:00Z",
                "origen_informativo": "publisher:bbc",
            }],
        }

        self.assertEqual(validate_editorial.validate_articles([article]), [])

        article["sources"][0]["fecha_publicacion"] = "fecha-inválida"
        self.assertTrue(any(
            "fecha_publicacion debe ser una fecha ISO 8601" in error
            for error in validate_editorial.validate_articles([article])
        ))

    def test_not_found_source_link_is_reported_without_raising(self):
        opener = Mock(side_effect=HTTPError("https://example.org/a", 404, "Not Found", {}, None))

        status, detail = validate_editorial.check_link(
            "https://example.org/a",
            opener=opener,
        )

        self.assertEqual((status, detail), ("broken", "404"))
        opener.assert_called_once()

    def test_request_url_percent_encodes_unicode_path_and_query(self):
        request_url = validate_editorial._request_url(
            "https://example.org/café?q=niño"
        )

        self.assertEqual(
            request_url,
            "https://example.org/caf%C3%A9?q=ni%C3%B1o",
        )

    def test_transient_link_error_is_retried_and_marked_unverified(self):
        opener = Mock(side_effect=URLError("temporary timeout"))
        with patch("scripts.validate_editorial.time.sleep"):
            status, detail = validate_editorial.check_link(
                "https://example.org/a",
                opener=opener,
                attempts=2,
            )

        self.assertEqual(status, "unverified")
        self.assertIn("temporary timeout", detail)
        self.assertEqual(opener.call_count, 2)

    def test_github_summary_does_not_duplicate_proposed_articles_count(self):
        from datetime import datetime, timezone
        from pathlib import Path
        import tempfile

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            borradores = root / "borradores"
            borradores.mkdir()
            (borradores / f"{today}-revision.md").write_text(
                "# Revisión\n"
                "- Feeds con error: 0.\n"
                "- Artículos RSS válidos ingeridos: 120.\n"
                "- Noticias nuevas propuestas: 1.\n"
                "- Candidatos pendientes por falta de corroboración: 4.\n",
                encoding="utf-8",
            )
            articles = [{"date": today, "editorial_schema_version": 2}]
            links = {"broken": [], "unverified": [], "checked": []}
            with patch.object(validate_editorial, "ROOT", root), patch.dict(
                "os.environ", {}, clear=False
            ):
                summary = validate_editorial._write_github_summary(articles, links)

        self.assertEqual(summary.count("- Noticias nuevas propuestas:"), 1)
        self.assertIn("- Feeds con error: 0.", summary)
        self.assertIn("- Artículos RSS válidos ingeridos: 120.", summary)

    def test_prose_audit_detects_robotic_drafts_cliches_chips_and_ellipses(self):
        clean_article = {
            "slug": "clean-story",
            "title": "Acuerdo energético bilateral entre Francia y España",
            "excerpt": "París y Madrid firmaron un convenio de interconexión eléctrica el 14 de diciembre.",
            "resumen_neutral": "París y Madrid firmaron un convenio de interconexión eléctrica el 14 de diciembre.",
            "editorial_schema_version": 2,
            "date": "2026-12-15",
            "body": [
                "Francia y España suscribieron un acuerdo energético el 14 de diciembre, según Reuters.",
                "Ambos gobiernos resaltaron el impacto en la seguridad de suministro europea.",
            ],
        }
        robotic_article = {
            "slug": "robotic-story",
            "title": "Titular RSS",
            "excerpt": "Lectura editorial de los reportes enlazados; separa lo que publican las fuentes.",
            "resumen_neutral": None,
            "editorial_schema_version": 2,
            "date": "2026-12-15",
            "body": [
                "Los titulares RSS enlazados de Reuters se agruparon como reportes del mismo acontecimiento.",
                "Es una interpretación preliminar basada en metadatos RSS.",
            ],
        }
        style_issue_article = {
            "slug": "cliche-story",
            "title": "Cumbre internacional",
            "excerpt": "Resumen con recorte truncado...",
            "resumen_neutral": "Resumen con recorte truncado...",
            "editorial_schema_version": 2,
            "date": "2026-12-15",
            "body": [
                "En el complejo tablero geopolítico esto ocurrirá con certeza.",
                "Referencia filtrada lote_04.json en el texto.",
            ],
        }

        audit = validate_editorial.audit_editorial_prose([clean_article, robotic_article, style_issue_article])
        self.assertEqual([item["slug"] for item in audit["robotic_drafts"]], ["robotic-story"])
        self.assertEqual([item["slug"] for item in audit["style_warnings"]], ["cliche-story"])
        issues_blob = " | ".join(audit["style_warnings"][0]["issues"])
        self.assertIn("clichés LLM", issues_blob)
        self.assertIn("lenguaje determinista", issues_blob)
        self.assertIn("chips de adjunto", issues_blob)
        self.assertIn("truncado con elipsis", issues_blob)

    def test_inspect_links_runs_concurrently_deduplicates_and_preserves_order(self):
        articles = [
            {
                "slug": "art-1",
                "sources": [
                    {"medio": "Medio A", "url": "https://ok1.example/a"},
                    {"medio": "Medio B", "url": "https://missing.example/404"},
                ],
            },
            {
                "slug": "art-2",
                "sources": [
                    {"medio": "Medio A dup", "url": "https://ok1.example/a"},
                    {"medio": "Medio C", "url": "https://ok2.example/b"},
                ],
            },
        ]

        class _FakeResp:
            def __init__(self, status):
                self.status = status
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        calls = []
        def fake_opener(request, timeout):
            calls.append(request.full_url)
            if "404" in request.full_url:
                raise HTTPError(request.full_url, 404, "Not Found", {}, None)
            return _FakeResp(200)

        res = validate_editorial.inspect_links(articles, opener=fake_opener, max_workers=4)
        self.assertEqual(len(calls), 3)  # URL duplicada se consulta una sola vez
        self.assertEqual([r["url"] for r in res["checked"]], ["https://ok1.example/a", "https://ok2.example/b"])
        self.assertEqual([r["url"] for r in res["broken"]], ["https://missing.example/404"])


if __name__ == "__main__":
    unittest.main()
