"""Pruebas unitarias para la parametrización y búsqueda por afinidad CC0 / Dominio Público."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from pydantic import ValidationError

from eje_global import CONFIG_DIR
from eje_global.archive.store import ArchiveStore
from eje_global.archive.writer import upsert_event_from_article
from eje_global.image_affinity import (
    DEFAULT_AFFINITY_CONFIG_PATH,
    ImageAffinityConfig,
    ImageCandidate,
    build_event_affinity_profile,
    build_query_affinity_profile,
    load_affinity_config,
    map_external_license,
    score_candidate,
    suggest_images_for_event,
)
from scripts.ingest_image import auto_ingest_for_event
from scripts.pr_editorial_summary import build_editorial_pr_summary
from scripts.validate_archive_sync import validate_archive_sync
from tests.test_archive_writer import _sample_v2_article


def _make_sample_jpeg(width: int = 1600, height: int = 900) -> bytes:
    img = Image.new("RGB", (width, height), color=(24, 62, 102))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


class ImageAffinityTests(unittest.TestCase):
    def test_repo_affinity_config_is_valid_and_covers_all_taxonomy_sectors(self):
        cfg = load_affinity_config(DEFAULT_AFFINITY_CONFIG_PATH)
        self.assertEqual(cfg.schema_version, 1)
        self.assertIn("wikimedia", cfg.enabled_providers)
        self.assertIn("openverse", cfg.enabled_providers)
        self.assertLessEqual(cfg.thresholds.min_suggest_score, cfg.thresholds.min_auto_select_score)

        taxonomy = json.loads((CONFIG_DIR / "taxonomy.json").read_text(encoding="utf-8"))
        for sector in taxonomy["strategic_sectors"]:
            self.assertIn(
                sector,
                cfg.sector_visual_queries,
                f"Falta mapeo visual en config/image_affinity.json para el sector '{sector}'.",
            )
            self.assertTrue(cfg.sector_visual_queries[sector])

    def test_affinity_config_rejects_disallowed_license_bad_weights_and_inverted_thresholds(self):
        base = json.loads(DEFAULT_AFFINITY_CONFIG_PATH.read_text(encoding="utf-8"))

        bad_lic = dict(base, allowed_licenses=["CC0", "CC BY-SA 4.0"])
        with self.assertRaises(ValidationError):
            ImageAffinityConfig.model_validate(bad_lic)

        bad_weights = dict(
            base,
            scoring_weights={
                "geography": 0.5,
                "theme": 0.5,
                "actors": 0.5,
                "source_priority": 0.0,
                "technical_quality": 0.0,
            },
        )
        with self.assertRaises(ValidationError):
            ImageAffinityConfig.model_validate(bad_weights)

        bad_thresh = dict(
            base,
            thresholds={"min_suggest_score": 0.80, "min_auto_select_score": 0.50},
        )
        with self.assertRaises(ValidationError):
            ImageAffinityConfig.model_validate(bad_thresh)

    def test_map_external_license_accepts_only_cc0_and_public_domain(self):
        self.assertEqual(map_external_license("CC0 1.0", ""), "CC0")
        self.assertEqual(map_external_license("cc0", "https://creativecommons.org/publicdomain/zero/1.0/"), "CC0")
        self.assertEqual(map_external_license("PD-USGov-NASA", ""), "PD-USGov")
        self.assertEqual(map_external_license("PD-USGov-Military-Navy", ""), "PD-USGov")
        self.assertEqual(map_external_license("Public domain", ""), "Public Domain")
        self.assertEqual(map_external_license("pdm", "https://creativecommons.org/publicdomain/mark/1.0/"), "Public Domain")

        # Licencias con atribución o restricciones quedan estrictamente excluidas
        self.assertIsNone(map_external_license("CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/"))
        self.assertIsNone(map_external_license("CC BY-SA 4.0", ""))
        self.assertIsNone(map_external_license("CC BY-NC-ND 4.0", ""))
        self.assertIsNone(map_external_license("Copyrighted", ""))
        self.assertIsNone(map_external_license("", ""))

    def test_build_event_affinity_profile_extracts_bilingual_corridor_country_and_sector(self):
        cfg = load_affinity_config()
        ev = {
            "slug": "2026-12-10-tension-estrecho-ormuz",
            "headline": "Tensión naval en el Estrecho de Ormuz eleva alertas sobre petroleros en Irán y Omán",
            "event_summary": "Aseguradoras marítimas ajustan primas ante maniobras cerca del golfo Pérsico.",
            "primary_region": "oriente-medio",
            "strategic_sectors": ["Recursos naturales y energía", "Infraestructuras estratégicas"],
            "actor_names": ["Irán", "Estados Unidos", "Omán"],
        }
        profile = build_event_affinity_profile(ev, config=cfg)

        self.assertIn("strait_of_hormuz", profile.matched_rule_ids)
        self.assertIn("Strait of Hormuz satellite", profile.queries)
        self.assertTrue(any("iran" in g.lower() for g in profile.geography_terms))
        self.assertTrue(any("united states" in a.lower() for a in profile.actor_terms))
        self.assertLessEqual(len(profile.queries), cfg.quality_gates.max_queries_per_event)

        # Palabras como "diplomacia" o "economía" no deben disparar erróneamente la sigla "ia"
        non_ai_ev = {
            "slug": "2026-12-10-diplomacia-economia-andina",
            "headline": "Diplomacia económica refuerza cooperación institucional en el Pacífico",
            "event_summary": "Acuerdo comercial sobre aranceles y puertos.",
            "primary_region": "america-latina",
            "strategic_sectors": ["Comercio y cadenas globales de suministro"],
        }
        non_ai_profile = build_event_affinity_profile(non_ai_ev, config=cfg)
        self.assertNotIn("semiconductors_ai_cables", non_ai_profile.matched_rule_ids)

        free_profile = build_query_affinity_profile("Panama Canal cargo ship", config=cfg)
        self.assertEqual(free_profile.queries[0], "Panama Canal cargo ship")

    def test_quality_gates_and_scoring_favor_high_affinity_editorial_photos(self):
        cfg = load_affinity_config()
        profile = build_event_affinity_profile(
            {
                "slug": "2026-12-10-ormuz",
                "headline": "Maniobras navales en el Estrecho de Ormuz tensionan el tráfico petrolero",
                "event_summary": "Seguimiento energético sobre Irán y el golfo Pérsico.",
                "primary_region": "oriente-medio",
                "strategic_sectors": ["Recursos naturales y energía"],
                "actor_names": ["Irán", "Estados Unidos"],
            },
            config=cfg,
        )

        # 1. Foto satelital NASA Earth Observatory de alta afinidad
        nasa_good = ImageCandidate(
            provider="wikimedia",
            title="Strait of Hormuz oil tanker shipping lane from orbit",
            description="Satellite view of the Strait of Hormuz between Iran and Oman by NASA Earth Observatory.",
            tags=["Strait of Hormuz", "Iran", "Persian Gulf", "Oil", "Satellite"],
            image_url="https://upload.wikimedia.org/hormuz_nasa.jpg",
            origin_url="https://commons.wikimedia.org/wiki/File:Hormuz_NASA.jpg",
            source="NASA Earth Observatory",
            license="PD-USGov",
            width=1600,
            height=900,
            mime="image/jpeg",
        )
        scored_good = score_candidate(nasa_good, profile, cfg)
        self.assertTrue(scored_good.accepted)
        self.assertTrue(scored_good.meets_suggest_threshold)
        self.assertTrue(scored_good.meets_auto_select_threshold)
        self.assertGreaterEqual(scored_good.score, 0.70)

        # 2. Foto irrelevante (alta resolución, CC0, pero sin afinidad temática ni geográfica)
        unrelated = ImageCandidate(
            provider="openverse",
            title="Alpine wildflower meadow in Switzerland summer",
            description="Colorful flowers in mountain valley.",
            tags=["flowers", "alps", "nature"],
            image_url="https://cdn.openverse.org/flowers.jpg",
            origin_url="https://openverse.org/image/flowers",
            source="Openverse",
            license="CC0",
            width=1600,
            height=900,
            mime="image/jpeg",
        )
        scored_unrelated = score_candidate(unrelated, profile, cfg)
        self.assertTrue(scored_unrelated.accepted)
        self.assertFalse(scored_unrelated.meets_suggest_threshold)
        self.assertFalse(scored_unrelated.meets_auto_select_threshold)
        self.assertLess(scored_unrelated.score, cfg.thresholds.min_suggest_score)

        # 3. Grabado antiguo con penalización blanda debe quedar muy por debajo de la foto NASA
        old_engraving = nasa_good.model_copy(
            update={
                "title": "19th century historical map engraving of Strait of Hormuz",
                "source": "Wikimedia Commons",
                "license": "Public Domain",
            }
        )
        scored_old = score_candidate(old_engraving, profile, cfg)
        self.assertTrue(scored_old.accepted)
        self.assertGreater(scored_old.breakdown["penalty"], 0.0)
        self.assertLess(scored_old.score, scored_good.score)

        # 4. Compuertas duras: bandera, SVG, baja resolución, retrato vertical y licencia no permitida
        rejected_cases = [
            (nasa_good.model_copy(update={"title": "Flag of Iran waving"}), "termino_excluido"),
            (nasa_good.model_copy(update={"image_url": "https://upload.wikimedia.org/map.svg", "mime": "image/svg+xml"}), "formato_bloqueado"),
            (nasa_good.model_copy(update={"width": 400, "height": 225}), "resolucion_insuficiente"),
            (nasa_good.model_copy(update={"width": 800, "height": 1400}), "relacion_aspecto_invalida"),
            (nasa_good.model_copy(update={"license": "CC BY-SA 4.0"}), "licencia_no_permitida"),
        ]
        for cand, expected_reason in rejected_cases:
            res = score_candidate(cand, profile, cfg)
            self.assertFalse(res.accepted)
            self.assertIn(expected_reason, res.rejection_reason or "")

    def test_mocked_provider_search_and_auto_select_threshold_behavior(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            archive_dir = tmp / "archive"
            data_file = tmp / "data" / "articles.json"
            store = ArchiveStore(archive_dir)

            art = _sample_v2_article(
                slug="2026-12-12-estrecho-ormuz-petroleros",
                title="Aumenta vigilancia naval en el Estrecho de Ormuz ante riesgos para petroleros",
                region="oriente-medio",
                region_label="Oriente Medio",
                date="2026-12-12",
            )
            art["categoria_geopolitica"] = ["Recursos naturales y energía", "Infraestructuras estratégicas"]
            art["actores_clave"] = ["Irán", "Estados Unidos"]
            upsert_event_from_article(art, store=store)
            ev = store.load_event_by_slug(art["slug"])

            wikimedia_payload = {
                "query": {
                    "pages": {
                        "1": {
                            "title": "File:Strait of Hormuz NASA Earth Observatory.jpg",
                            "imageinfo": [{
                                "url": "https://upload.wikimedia.org/hormuz_sat.jpg",
                                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Strait_of_Hormuz_NASA.jpg",
                                "width": 1800,
                                "height": 1000,
                                "mime": "image/jpeg",
                                "extmetadata": {
                                    "LicenseShortName": {"value": "PD-USGov-NASA"},
                                    "ImageDescription": {"value": "Satellite view of Strait of Hormuz oil shipping lanes between Iran and Oman."},
                                    "Credit": {"value": "NASA Earth Observatory"},
                                    "Categories": {"value": "Strait of Hormuz|Persian Gulf|Oil tankers"},
                                },
                            }],
                        },
                        "2": {
                            "title": "File:Restricted CC-BY photo of Hormuz.jpg",
                            "imageinfo": [{
                                "url": "https://upload.wikimedia.org/ccby_hormuz.jpg",
                                "descriptionurl": "https://commons.wikimedia.org/wiki/File:CCBY_Hormuz.jpg",
                                "width": 1800,
                                "height": 1000,
                                "mime": "image/jpeg",
                                "extmetadata": {
                                    "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                    "ImageDescription": {"value": "Must be dropped because CC BY-SA is not CC0/PD."},
                                },
                            }],
                        },
                        "3": {
                            "title": "File:Flag of Iran.svg",
                            "imageinfo": [{
                                "url": "https://upload.wikimedia.org/flag_iran.svg",
                                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Flag_of_Iran.svg",
                                "width": 1200,
                                "height": 700,
                                "mime": "image/svg+xml",
                                "extmetadata": {
                                    "LicenseShortName": {"value": "Public domain"},
                                    "ImageDescription": {"value": "Flag of Iran"},
                                },
                            }],
                        },
                    }
                }
            }
            openverse_payload = {
                "results": [
                    {
                        "title": "Oil tanker navigating Persian Gulf maritime shipping lane",
                        "url": "https://cdn.openverse.org/tanker_gulf.jpg",
                        "foreign_landing_url": "https://openverse.org/image/tanker_gulf",
                        "source": "flickr",
                        "license": "cc0",
                        "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
                        "width": 1400,
                        "height": 800,
                        "tags": [{"name": "tanker"}, {"name": "persian gulf"}, {"name": "oil"}],
                    },
                    {
                        "title": "Tiny thumbnail",
                        "url": "https://cdn.openverse.org/tiny.jpg",
                        "foreign_landing_url": "https://openverse.org/image/tiny",
                        "source": "flickr",
                        "license": "cc0",
                        "width": 300,
                        "height": 200,
                    },
                ]
            }

            jpeg_bytes = _make_sample_jpeg(1800, 1000)

            def fake_opener(req, timeout=15):
                url = req.full_url
                if "commons.wikimedia.org/w/api.php" in url:
                    return io.BytesIO(json.dumps(wikimedia_payload).encode("utf-8"))
                if "api.openverse.org/v1/images" in url:
                    return io.BytesIO(json.dumps(openverse_payload).encode("utf-8"))
                if url == "https://upload.wikimedia.org/hormuz_sat.jpg":
                    return io.BytesIO(jpeg_bytes)
                raise AssertionError(f"URL inesperada en prueba: {url}")

            # 1. Sugerencia ordenada: debe descartar CC BY-SA, rechazar SVG/tiny y poner NASA #1
            res = suggest_images_for_event(ev, opener=fake_opener)
            self.assertGreaterEqual(len(res["candidates"]), 1)
            top = res["candidates"][0]
            self.assertEqual(top["candidate"]["source"], "NASA Earth Observatory")
            self.assertEqual(top["candidate"]["license"], "PD-USGov")
            self.assertTrue(top["meets_auto_select_threshold"])
            self.assertIsNotNone(res["best_auto_candidate"])

            # 2. Si el umbral exigido es inalcanzable (0.99), --auto-select omite limpiamente sin tocar el evento
            skipped = auto_ingest_for_event(
                slug=art["slug"],
                min_score=0.99,
                repo_root=tmp,
                archive_dir=archive_dir,
                articles_json=data_file,
                update_event=True,
                search_opener=fake_opener,
            )
            self.assertFalse(skipped["selected"])
            self.assertIsNone(store.load_event_by_slug(art["slug"]).image)

            # 3. Con umbral por defecto, --auto-select descarga, convierte a WebP y actualiza archive + articles.json
            selected = auto_ingest_for_event(
                slug=art["slug"],
                repo_root=tmp,
                archive_dir=archive_dir,
                articles_json=data_file,
                update_event=True,
                search_opener=fake_opener,
                download_opener=fake_opener,
            )
            self.assertTrue(selected["selected"])
            out_webp = tmp / "assets" / "images" / "articles" / f"{art['slug']}.webp"
            self.assertTrue(out_webp.is_file())
            reloaded = store.load_event_by_slug(art["slug"])
            self.assertIsNotNone(reloaded.image)
            self.assertEqual(reloaded.image.source, "NASA Earth Observatory")
            self.assertEqual(reloaded.image.license, "PD-USGov")

    def test_validate_archive_sync_flags_broken_affinity_config_and_pr_summary_shows_hints(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            archive_dir = tmp / "archive"
            data_file = tmp / "data" / "articles.json"
            store = ArchiveStore(archive_dir)

            art_no_img = _sample_v2_article(
                slug="2026-12-12-suez-sin-imagen",
                title="Tránsito en el Canal de Suez enfrenta nuevos desvíos comerciales",
                region="oriente-medio",
                region_label="Oriente Medio",
            )
            upsert_event_from_article(art_no_img, store=store)
            ev_path = store.event_path(store.load_event_by_slug(art_no_img["slug"]))
            rel_ev = ev_path.relative_to(tmp).as_posix()

            # Resumen de PR debe incluir indicador de imágenes y sugerencia de búsqueda para fichas sin foto
            md = build_editorial_pr_summary(cwd=tmp, changed_files=[("A", rel_ev)])
            self.assertIn("| Fichas con imagen WebP CC0/PD | **0** |", md)
            self.assertIn("Sin imagen (fallback CSS)", md)
            self.assertIn(f"python scripts/ingest_image.py --suggest --slug {art_no_img['slug']}", md)
            self.assertIn("Suez Canal", md)

            # validate_archive_sync debe reportar un config/image_affinity.json malformado
            cfg_dir = tmp / "config"
            cfg_dir.mkdir(parents=True, exist_ok=True)
            (cfg_dir / "image_affinity.json").write_text(
                json.dumps({"schema_version": 1, "allowed_licenses": ["All Rights Reserved"]}),
                encoding="utf-8",
            )
            data_file.parent.mkdir(parents=True, exist_ok=True)
            data_file.write_text("[]", encoding="utf-8")
            errors, _ = validate_archive_sync(
                archive_dir=archive_dir,
                articles_json=data_file,
                repo_root=tmp,
            )
            self.assertTrue(any("config/image_affinity.json inválido" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
