"""Pruebas de integración end-to-end: ingesta -> archive/events/ -> build_site/dist/ -> validadores."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eje_global import ROOT as REPO_ROOT
from eje_global.archive.sqlite_index import SQLiteArchiveIndex
from eje_global.archive.store import ArchiveStore
from eje_global.archive.writer import rebuild_articles_projection, upsert_event_from_article
from eje_global.build.renderer import SiteRenderer
from scripts import update_news
from scripts.build_dist import build_dist
from scripts.validate_archive_sync import validate_archive_sync
from scripts.validate_navigation_and_routing import validate_site
from tests.test_archive_writer import _sample_v2_article


def _prepare_temp_site_root(tmp: Path) -> Path:
    """Copia activos estáticos mínimos para compilar dist/ en un directorio aislado."""
    for filename in ("styles.css", "app.js", "CNAME", ".nojekyll", "robots.txt", "guia-editorial.html"):
        shutil.copy2(REPO_ROOT / filename, tmp / filename)
    (tmp / "articulos").mkdir(parents=True, exist_ok=True)
    (tmp / "regiones").mkdir(parents=True, exist_ok=True)
    (tmp / "data").mkdir(parents=True, exist_ok=True)
    return tmp


class EndToEndPipelineTests(unittest.TestCase):
    def test_full_pipeline_ingest_archive_build_dist_and_validate(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = _prepare_temp_site_root(Path(tmpdir))
            archive_dir = tmp / "archive"
            data_file = tmp / "data" / "articles.json"
            articles_dir = tmp / "articulos"
            dist_dir = tmp / "dist"
            sqlite_path = tmp / "build" / "observatorio.sqlite"

            es_article = _sample_v2_article(
                slug="2026-12-06-acuerdo-energetico-europeo",
                title="Unión Europea pacta nuevas reservas estratégicas de gas para el invierno",
                region="europa-eurasia",
                region_label="Europa y Eurasia",
                original_language="es",
                route_to_global=False,
            )
            en_article = _sample_v2_article(
                slug="2026-12-06-hormuz-naval-patrols",
                title="Allied naval forces expand maritime patrols near the Strait of Hormuz",
                region="oriente-medio",
                region_label="Oriente Medio",
                original_language="en",
                route_to_global=False,  # debe convertirse en True
            )
            archived_article = _sample_v2_article(
                slug="2026-12-06-duplicado-archivado",
                title="Artículo archivado que no debe aparecer en dist ni en sitemap",
                region="global",
                region_label="Agenda global",
                original_language="es",
            )

            # 1. Sembrar un evento archivado previo en archive/events/
            store = ArchiveStore(archive_dir)
            upsert_event_from_article(archived_article, store=store)
            arch_ev = store.load_event_by_slug(archived_article["slug"])
            store.save_event(arch_ev.model_copy(update={"editorial_status": "archived"}))

            # 2. Simular ingesta diaria vía persist_articles_to_archive (incluyendo intento de reingestar el archivado)
            projected, saved = update_news.persist_articles_to_archive(
                [es_article, en_article, archived_article],
                archive_dir=archive_dir,
                data_file=data_file,
            )
            self.assertEqual(saved, 2)
            self.assertEqual(len(projected), 2)

            # 3. Generar páginas HTML de los artículos nuevos
            with patch.object(update_news, "ARTICLES_DIR", articles_dir), patch.object(
                update_news, "ROOT", tmp
            ):
                update_news.build_article_pages(projected)

            # 4. Compilar índice SQLite, sitio Jinja2 y artefacto dist/
            with patch.dict(os.environ, {"BUILD_VERSION": "e2etest1"}):
                sqlite_idx = SQLiteArchiveIndex(sqlite_path)
                idx_stats = sqlite_idx.rebuild_from_store(store)
                self.assertEqual(idx_stats["events"], 3)

                renderer = SiteRenderer(tmp, build_version="e2etest1")
                render_stats = renderer.render_all(store, rebuild_articles=False)
                self.assertEqual(render_stats["total_events"], 2)
                self.assertEqual(render_stats["archived_events"], 1)

                build_dist(tmp, dist_dir)

                # 5. Validar sincronización estricta archive <-> data/articles.json <-> dist/
                sync_errors, sync_stats = validate_archive_sync(
                    archive_dir=archive_dir,
                    articles_json=data_file,
                    dist_root=dist_dir,
                    expected_cname="geopolitycs.com",
                )
                self.assertEqual(sync_errors, [])
                self.assertEqual(sync_stats["published"], 2)
                self.assertEqual(sync_stats["archived"], 1)

                # 6. Validar cache busting ?v=e2etest1, ruteo no-español a Agenda Global y cero duplicados
                nav_errors = validate_site(
                    dist_dir,
                    archive_dir=archive_dir,
                    expected_version="e2etest1",
                )
                self.assertEqual(nav_errors, [])

    def test_validate_archive_sync_catches_orphan_articles_resurrection_and_missing_cname(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = _prepare_temp_site_root(Path(tmpdir))
            archive_dir = tmp / "archive"
            data_file = tmp / "data" / "articles.json"
            articles_dir = tmp / "articulos"
            dist_dir = tmp / "dist"

            store = ArchiveStore(archive_dir)
            pub_art = _sample_v2_article(
                slug="2026-12-06-publicado",
                title="Acuerdo portuario en el Mediterráneo oriental",
                region="europa-eurasia",
                region_label="Europa y Eurasia",
            )
            arch_art = _sample_v2_article(
                slug="2026-12-06-archivado",
                title="Nota archivada",
            )
            upsert_event_from_article(pub_art, store=store)
            upsert_event_from_article(arch_art, store=store)
            arch_ev = store.load_event_by_slug(arch_art["slug"])
            store.save_event(arch_ev.model_copy(update={"editorial_status": "archived"}))

            projected = rebuild_articles_projection(store=store, output_path=data_file)
            with patch.object(update_news, "ARTICLES_DIR", articles_dir), patch.object(
                update_news, "ROOT", tmp
            ):
                update_news.build_article_pages(projected)

            SiteRenderer(tmp, build_version="guard123").render_all(store, rebuild_articles=False)
            build_dist(tmp, dist_dir)

            # Inyectar fallos simulados: artículo huérfano (bug PR #20), resurrección de archivado y falta CNAME
            tampered = json.loads(data_file.read_text(encoding="utf-8"))
            tampered.append({"slug": "2026-12-06-huerfano-pr20", "title": "Solo en articles.json"})
            tampered.append({"slug": arch_art["slug"], "id": arch_ev.event_id, "title": "Resucitado"})
            data_file.write_text(json.dumps(tampered, ensure_ascii=False, indent=2), encoding="utf-8")
            (dist_dir / "CNAME").unlink()

            errors, _ = validate_archive_sync(
                archive_dir=archive_dir,
                articles_json=data_file,
                dist_root=dist_dir,
                expected_cname="geopolitycs.com",
            )
            joined = "\n".join(errors)
            self.assertIn("2026-12-06-huerfano-pr20", joined)
            self.assertIn("resucitados", joined)
            self.assertIn("Falta dist/CNAME", joined)


if __name__ == "__main__":
    unittest.main()
