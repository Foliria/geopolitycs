"""Pruebas unitarias para la sincronización de dossiers desde Google Docs / Markdown."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from eje_global.archive.store import ArchiveStore
from scripts.sync_dossiers import parse_dossier_file, sync_dossiers
from scripts.validate_editorial import validate_articles


GDOCS_EXPORT_SAMPLE = """\ufeff**Título:** Corredor del Estrecho de Malaca y seguridad energética
**Subtítulo:** El tráfico marítimo entre el océano Índico y el mar de China Meridional concentra un punto crítico para el comercio mundial de hidrocarburos.
**Región:** Indo-Pacífico
**Estado:** publicado
**Fecha:** 2026-12-22
**Fuentes:**
* Administración de Información Energética de EE\\. UU\\. | [https://www.eia.gov/international/analysis/special-topics/World_Oil_Transit_Chokepoints](https://www.eia.gov/international/analysis/special-topics/World_Oil_Transit_Chokepoints)
* [UNCTAD Maritime Transport](https://unctad.org/topic/transport-and-trade-logistics)

---

## Importancia estratégica del paso marítimo

El estrecho de Malaca canaliza una proporción sustancial del crudo importado por las economías de Asia Oriental y del tráfico de contenedores entre Europa y el Pacífico. Su estrechez geográfica convierte la seguridad de navegación en una prioridad constante para los Estados ribereños y las potencias usuarias.

## Variables diplomáticas y rutas alternativas

Los proyectos de oleoductos terrestres y corredores ferroviarios buscan reducir la dependencia exclusiva del estrecho, aunque las restricciones de costo y capacidad mantienen abierta la vulnerabilidad logística frente a crisis navales.
"""


DRAFT_SAMPLE = """---
Título: Borrador en progreso sobre semiconductores
Subtítulo: Notas preliminares que aún no deben publicarse.
Región: indo-pacifico
Estado: borrador
Fecha: 2026-12-22
---

Primer párrafo borrador todavía en revisión interna.

Segundo párrafo borrador incompleto.
"""


class SyncDossiersTests(unittest.TestCase):
    def test_parse_gdocs_markdown_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "corredor-malaca.md"
            p.write_text(GDOCS_EXPORT_SAMPLE, encoding="utf-8")
            parsed, errors = parse_dossier_file(p)
            self.assertEqual(errors, [])
            self.assertIsNotNone(parsed)
            assert parsed is not None
            self.assertEqual(parsed.slug, "corredor-malaca")
            self.assertEqual(parsed.region, "indo-pacifico")
            self.assertEqual(parsed.region_label, "Indo-Pacífico")
            self.assertEqual(parsed.status, "publicado")
            self.assertEqual(len(parsed.sources), 2)
            self.assertEqual(
                parsed.sources[0].url,
                "https://www.eia.gov/international/analysis/special-topics/World_Oil_Transit_Chokepoints",
            )
            self.assertEqual(parsed.sources[1].name, "UNCTAD Maritime Transport")
            self.assertEqual(parsed.body[0], "## Importancia estratégica del paso marítimo")
            self.assertEqual(len(parsed.body), 4)

    def test_sync_skips_drafts_publishes_updates_and_archives_immutably(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            dossiers_dir = tmp_root / "contenido" / "dossiers"
            archive_dir = tmp_root / "archive"
            articles_json = tmp_root / "data" / "articles.json"
            dossiers_dir.mkdir(parents=True)

            (dossiers_dir / "_plantilla_dossier.md").write_text(GDOCS_EXPORT_SAMPLE, encoding="utf-8")
            (dossiers_dir / "README.md").write_text("# Docs\n", encoding="utf-8")
            (dossiers_dir / "borrador-chips.md").write_text(DRAFT_SAMPLE, encoding="utf-8")
            pub_file = dossiers_dir / "corredor-malaca.md"
            pub_file.write_text(GDOCS_EXPORT_SAMPLE, encoding="utf-8")

            report = sync_dossiers(
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertEqual(report["errors"], [])
            self.assertEqual(report["scanned"], 2)
            self.assertEqual(report["drafts_skipped"], ["borrador-chips"])
            self.assertEqual(report["published"], ["corredor-malaca"])

            store = ArchiveStore(archive_dir)
            ev = store.load_event_by_slug("corredor-malaca")
            self.assertIsNotNone(ev)
            assert ev is not None
            self.assertTrue(ev.is_dossier)
            self.assertEqual(ev.editorial_status, "published")
            self.assertEqual(len(store.load_all_dossiers()), 1)

            projected = json.loads(articles_json.read_text(encoding="utf-8"))
            self.assertEqual(len(projected), 1)
            self.assertTrue(projected[0]["is_dossier"])
            self.assertEqual(validate_articles(projected), [])

            # Actualizar contenido preserva event_id y agrega CorrectionLog
            pub_file.write_text(
                GDOCS_EXPORT_SAMPLE + "\nUn tercer bloque actualizado con seguimiento diplomático reciente.\n",
                encoding="utf-8",
            )
            report2 = sync_dossiers(
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertEqual(report2["updated"], ["corredor-malaca"])
            ev2 = store.load_event_by_slug("corredor-malaca")
            assert ev2 is not None
            self.assertEqual(ev2.event_id, ev.event_id)
            self.assertEqual(len(ev2.corrections), 1)

            # Archivar inmutablemente
            pub_file.write_text(
                GDOCS_EXPORT_SAMPLE.replace("**Estado:** publicado", "**Estado:** archivado"),
                encoding="utf-8",
            )
            report3 = sync_dossiers(
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertEqual(report3["archived"], ["corredor-malaca"])
            ev3 = store.load_event_by_slug("corredor-malaca")
            assert ev3 is not None
            self.assertEqual(ev3.editorial_status, "archived")
            self.assertEqual(json.loads(articles_json.read_text(encoding="utf-8")), [])

    def test_rejects_deterministic_predictions_in_published_dossier(self) -> None:
        bad = GDOCS_EXPORT_SAMPLE.replace(
            "mantienen abierta la vulnerabilidad",
            "inevitablemente provocará el cierre total del comercio",
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "malaca-bad.md"
            p.write_text(bad, encoding="utf-8")
            parsed, errors = parse_dossier_file(p)
            self.assertIsNone(parsed)
            self.assertTrue(any("predictivo determinista" in e for e in errors))

    def test_parse_real_gdrive_export_blank_line_and_escaped_colon(self) -> None:
        real_export = """**Título:** Canal de Panamá y gestión hídrica  
**Subtítulo:** Las restricciones de calado redefinen la logística marítima entre el Atlántico y el Pacífico.  
**Región:** america-latina  
**Estado:** publicado  
**Fecha:** 2026-12-22  
**Slug:** canal-panama-gestion-hidrica  
**Fuentes:**

* Autoridad del Canal de Panamá \\| https\\://pancanal.com/informe-hidrico  
* UNCTAD \\| https\\://unctad.org/maritime-report

## Contexto y planteamiento

La variabilidad climática en la cuenca del lago Gatún ha obligado a ajustar el número de tránsitos diarios y los límites de calado para buques neopanamax.

## Variables logísticas abiertas

Las navieras evalúan rutas alternas y proyectos de nuevos reservorios, mientras la competitividad del corredor depende de inversiones de mediano plazo.
"""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "panama.md"
            p.write_text(real_export, encoding="utf-8")
            parsed, errors = parse_dossier_file(p)
            self.assertEqual(errors, [])
            self.assertIsNotNone(parsed)
            assert parsed is not None
            self.assertEqual(parsed.slug, "canal-panama-gestion-hidrica")
            self.assertEqual(len(parsed.sources), 2)
            self.assertEqual(parsed.sources[0].url, "https://pancanal.com/informe-hidrico")
            self.assertEqual(parsed.sources[1].url, "https://unctad.org/maritime-report")
            self.assertEqual(parsed.body[0], "## Contexto y planteamiento")


if __name__ == "__main__":
    unittest.main()
