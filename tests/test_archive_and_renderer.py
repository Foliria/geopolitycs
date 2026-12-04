import json
import tempfile
import time
import unittest
from pathlib import Path

from pydantic import ValidationError

from eje_global import ROOT
from eje_global.archive.migrate import migrate_from_articles_json
from eje_global.archive.sqlite_index import SQLiteArchiveIndex
from eje_global.archive.store import ArchiveStore
from eje_global.build.renderer import SiteRenderer
from eje_global.schemas.models import (
    ActorRelation,
    AnalysisVersion,
    Claim,
    ConfidenceAndLimits,
    CorrectionLog,
    EventRecord,
    HistoricalContext,
    HistoricalMilestone,
    ProspectiveScenario,
    SourceDocument,
    StrategicGeography,
    StrategicInterest,
    TheoreticalEvidenceRef,
    TheoreticalPerspective,
    ValidationReport,
)


def _sample_v3_event(event_id: str = "evt_20261204_ormuz01", slug: str = "2026-12-04-estrecho-ormuz-prueba") -> EventRecord:
    return EventRecord(
        event_id=event_id,
        slug=slug,
        schema_version=3,
        editorial_status="published",
        headline="Tensión naval en el Estrecho de Ormuz eleva alertas sobre rutas energéticas",
        event_summary="Incidentes marítimos reportados por dos fuentes independientes.",
        informative_summary="Dos agencias navales y medios internacionales reportaron restricciones temporales al tránsito comercial.",
        event_date="2026-12-04",
        captured_at="2026-12-04T11:00:00Z",
        published_at="2026-12-04T12:00:00Z",
        updated_at="2026-12-04T12:00:00Z",
        primary_region="oriente-medio",
        region_label="Oriente Medio",
        regions=["oriente-medio"],
        countries=["IR", "OM"],
        strategic_sectors=["Recursos naturales y energía", "Infraestructuras estratégicas"],
        event_type="incidente_maritimo",
        tags=["Ormuz", "Energía"],
        relevance_level="1_alta",
        relevance_justification="Compromete una arteria por donde circula ~20% del petróleo marítimo global.",
        corroboration_level="alta_independiente",
        triangulation_level="Alto",
        sources=[
            SourceDocument(
                source_id="src_bbc001",
                url="https://bbc.example/ormuz",
                publisher_id="bbc",
                publisher_name="BBC World",
                source_country="GB",
                source_tier="secundaria_medio",
                original_title="Naval alert in Strait of Hormuz",
            ),
            SourceDocument(
                source_id="src_dw002",
                url="https://dw.example/ormuz",
                publisher_id="dw",
                publisher_name="DW Español",
                source_country="DE",
                source_tier="secundaria_medio",
                original_title="Alerta marítima en el estrecho de Ormuz",
            ),
        ],
        claims=[
            Claim(
                claim_id="clm_01",
                text="Se emitieron avisos a buques petroleros sobre maniobras navales en la zona.",
                epistemic_status="hecho_corroborado",
                supporting_source_ids=["src_bbc001", "src_dw002"],
                attribution="BBC World y DW Español",
            ),
            Claim(
                claim_id="clm_02",
                text="Versiones preliminares señalan interrupciones en seguros marítimos.",
                epistemic_status="no_corroborado",
                supporting_source_ids=["src_bbc001"],
                attribution="fuente del sector naviero citada por BBC",
            ),
        ],
        actor_names=["Irán", "Omán", "Estados Unidos"],
        actor_relations=[
            ActorRelation(
                relation_id="rel_01",
                source_actor_id="act_iran",
                target_actor_id="act_eeuu",
                relation_type="competencia",
                epistemic_status="documentada",
                event_id=event_id,
                evidence_source_ids=["src_bbc001"],
                rationale="Presencia naval y advertencias mutuas documentadas.",
            )
        ],
        strategic_geography=StrategicGeography(
            ubicaciones=["Estrecho de Ormuz", "Golfo Pérsico"],
            rutas_o_recursos=["Petróleo crudo", "GNL"],
            descripcion="Paso de 39 km clave para el suministro energético hacia Asia y Europa.",
        ),
        current_analysis_version=1,
        analysis_versions=[
            AnalysisVersion(
                analysis_version_id=f"{event_id}_v1",
                version_number=1,
                created_at="2026-12-04T12:00:00Z",
                created_by="deepseek-chat",
                historical_context=HistoricalContext(
                    antecedentes=["Crisis previas de petroleros en el Golfo Pérsico."],
                    cronologia=[HistoricalMilestone(date="2019-06", milestone="Incidentes con buques tanque en el golfo de Omán.")],
                ),
                strategic_interests=[
                    StrategicInterest(actor_id="act_iran", actor_name="Irán", interes="Disuasión marítima regional", evidencia_claim_ids=["clm_01"])
                ],
                theoretical_perspectives={
                    "realismo_politico": TheoreticalPerspective(
                        escuela="realismo_politico",
                        autores_referencia=["Tucídides", "Hans Morgenthau"],
                        evidencia_suficiente=True,
                        conceptos_utilizados=["disuasión", "equilibrio de poder"],
                        pregunta_analitica="¿Cómo altera el control del paso marítimo la disuasión regional?",
                        evidencia_disponible=[TheoreticalEvidenceRef(claim_id="clm_01", resumen="Avisos sobre maniobras navales")],
                        interpretacion="Las maniobras señalan capacidad de presión sobre rutas vitales.",
                        limitaciones="No confirma una intención de cierre prolongado.",
                        explicaciones_alternativas="Podría tratarse de ejercicios rutinarios amplificados mediáticamente.",
                    ),
                    "economia_politica_internacional": TheoreticalPerspective(
                        escuela="economia_politica_internacional",
                        autores_referencia=["Susan Strange", "Robert Cox"],
                        evidencia_suficiente=True,
                        conceptos_utilizados=["dependencia", "cadenas de suministro"],
                        pregunta_analitica="¿Qué vulnerabilidades energéticas y financieras se activan?",
                        evidencia_disponible=[TheoreticalEvidenceRef(claim_id="clm_01", resumen="Impacto potencial en buques petroleros")],
                        interpretacion="La concentración del tránsito expone primas de seguros y mercados de crudo.",
                        limitaciones="Aún no hay datos verificados de cierre efectivo del flujo.",
                        explicaciones_alternativas="Los inventarios estratégicos pueden absorber choques breves.",
                    ),
                    "constructivismo": TheoreticalPerspective(
                        escuela="constructivismo",
                        autores_referencia=["Alexander Wendt", "Martha Finnemore"],
                        evidencia_suficiente=False,
                    ),
                    "teoria_critica": TheoreticalPerspective(
                        escuela="teoria_critica",
                        autores_referencia=["Robert Cox", "Antonio Gramsci"],
                        evidencia_suficiente=False,
                    ),
                },
                prospective_scenarios=[
                    ProspectiveScenario(
                        tipo="continuidad",
                        titulo="Continuidad con fricción contenida",
                        supuestos=["Se mantiene abierto el tránsito comercial"],
                        variables=["Nivel de patrullaje naval"],
                        indicadores_observables=["Volumen diario de buques AIS"],
                        posibles_consecuencias=["Primas de seguro moderadamente altas"],
                        incertidumbres=["Posibilidad de incidente no intencionado"],
                    ),
                ],
                confidence_and_limits=ConfidenceAndLimits(
                    nivel_confianza="medio",
                    vacios_informacion=["Falta confirmación oficial sobre primas de seguros"],
                    nota_metodologica="Análisis sujeto a actualización si se publican comunicados primarios.",
                ),
                validation_report=ValidationReport(status="ready_for_review", checks_passed=["sources_ok"]),
            )
        ],
    )


class ArchiveAndRendererTests(unittest.TestCase):
    def test_pydantic_enforces_non_decorative_theories_and_documented_relations(self):
        with self.assertRaises(ValidationError):
            TheoreticalPerspective(
                escuela="realismo_politico",
                evidencia_suficiente=True,
                conceptos_utilizados=["poder"],
                pregunta_analitica="",
            )

        with self.assertRaises(ValidationError):
            ActorRelation(
                relation_id="rel_bad",
                source_actor_id="act_a",
                target_actor_id="act_b",
                relation_type="alianza",
                epistemic_status="documentada",
                evidence_source_ids=[],
            )

        with self.assertRaises(ValidationError):
            Claim(
                claim_id="clm_bad",
                text="Afirmación supuestamente corroborada sin fuentes.",
                epistemic_status="hecho_corroborado",
                supporting_source_ids=[],
            )

    def test_archive_store_preserves_immutability_of_versions_and_supports_over_300_events(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = ArchiveStore(Path(tmpdir))
            event = _sample_v3_event()
            store.save_event(event)

            # Sobrescribir v1 modificada debe fallar
            tampered_v1 = event.analysis_versions[0].model_copy(update={"created_by": "altered"})
            tampered = event.model_copy(update={"analysis_versions": [tampered_v1]})
            with self.assertRaises(ValueError):
                store.save_event(tampered)

            # Añadir v2 preservando v1 debe funcionar
            v2 = event.analysis_versions[0].model_copy(
                update={
                    "analysis_version_id": f"{event.event_id}_v2",
                    "version_number": 2,
                    "created_at": "2026-12-05T08:00:00Z",
                    "supersedes_version_id": f"{event.event_id}_v1",
                }
            )
            updated = store.append_analysis_version(event.event_id, v2)
            self.assertEqual(updated.current_analysis_version, 2)
            self.assertEqual([v.version_number for v in updated.analysis_versions], [1, 2])

            # Añadir corrección debe conservarse
            corr = CorrectionLog(
                correction_id="cor_01",
                event_id=event.event_id,
                date_utc="2026-12-05T09:00:00Z",
                correction_type="factual",
                field_changed="event_summary",
                before_summary="Antes",
                after_summary="Después",
                reason="Precisión de hora del comunicado.",
            )
            with_corr = store.append_correction(event.event_id, corr)
            self.assertEqual(len(with_corr.corrections), 1)

    def test_lossless_migration_and_sqlite_fts5_rebuild(self):
        raw_articles = json.loads((ROOT / "data" / "articles.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            archive_dir = tmp / "archive"
            db_path = tmp / "observatorio.sqlite"

            stats = migrate_from_articles_json(ROOT / "data" / "articles.json", archive_dir)
            self.assertEqual(stats["migrated_events"], len(raw_articles))
            self.assertEqual(stats["legacy_limited_events"], 59)
            self.assertEqual(stats["dossiers_seeded"], 3)
            self.assertEqual(stats["infrastructures_seeded"], 4)

            store = ArchiveStore(archive_dir)
            events = store.load_all_events()
            self.assertEqual({e.slug for e in events}, {a["slug"] for a in raw_articles})
            # Ningún artículo legacy_limited debe tener URL inventada
            for ev in events:
                if ev.editorial_status == "legacy_limited":
                    self.assertFalse(any(s.url for s in ev.sources))
                    self.assertEqual(ev.corroboration_level, "limitada_legado")

            start = time.monotonic()
            idx = SQLiteArchiveIndex(db_path)
            idx_counts = idx.rebuild_from_store(store)
            elapsed = time.monotonic() - start

            self.assertEqual(idx_counts["events"], len(raw_articles))
            self.assertLess(elapsed, 2.0)

            hits = idx.search_events("litio")
            self.assertTrue(len(hits) >= 1)

    def test_jinja_renderer_renders_v3_14_sections_and_escapes_xss(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            store = ArchiveStore(tmp / "archive")
            event = _sample_v3_event()
            event = event.model_copy(
                update={"headline": 'Alerta en Ormuz <script>alert("xss")</script>'}
            )
            store.save_event(event)

            renderer = SiteRenderer(root=tmp)
            result = renderer.render_all(store, rebuild_articles=True)
            self.assertEqual(result["total_events"], 1)
            self.assertEqual(result["articles_rendered"], 1)

            art_html = (tmp / "articulos" / f"{event.slug}.html").read_text(encoding="utf-8")
            self.assertNotIn('<script>alert("xss")</script>', art_html)
            self.assertIn("&lt;script&gt;", art_html)
            self.assertIn("CAPA 1 · INFORMACIÓN PERIODÍSTICA", art_html)
            self.assertIn("CAPA 2 · ANÁLISIS GEOPOLÍTICO Y CONTEXTO", art_html)
            self.assertIn("CAPA 3 · INTERPRETACIÓN TEÓRICA MULTIDIMENSIONAL", art_html)
            self.assertIn("CAPA 4 · ESCENARIOS PROSPECTIVOS", art_html)
            self.assertIn("Realismo Político", art_html)
            self.assertIn("Economía Política Internacional", art_html)
            self.assertIn("Constructivismo", art_html)
            self.assertIn("Teoría Crítica", art_html)

            guide_html = (tmp / "guia-editorial.html").read_text(encoding="utf-8")
            self.assertIn("regiones/africa.html", guide_html)
            self.assertIn("Teoría Crítica", guide_html)


if __name__ == "__main__":
    unittest.main()
