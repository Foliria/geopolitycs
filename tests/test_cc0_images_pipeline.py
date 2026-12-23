"""Pruebas unitarias e integración para el pipeline de imágenes CC0 / Dominio Público (WebP)."""

from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from eje_global import ROOT as REPO_ROOT
from eje_global.archive.store import ArchiveStore
from eje_global.archive.writer import rebuild_articles_projection, upsert_event_from_article
from eje_global.build.renderer import SiteRenderer
from eje_global.images import ALLOWED_IMAGE_LICENSES, convert_bytes_to_clean_webp
from eje_global.schemas.models import EventImage
from scripts import validate_editorial
from scripts.build_dist import build_dist
from scripts.ingest_image import ingest_image
from scripts.validate_archive_sync import validate_archive_sync
from scripts.validate_navigation_and_routing import validate_site
from tests.test_archive_writer import _sample_v2_article


def _make_jpeg_with_exif(width: int = 2000, height: int = 1000) -> bytes:
    """Genera un JPEG sintético con etiquetas EXIF para comprobar redimensionado y limpieza."""
    img = Image.new("RGB", (width, height), color=(32, 74, 118))
    exif = Image.Exif()
    exif[0x010F] = "CameraMakerTest"  # Make
    exif[0x013B] = "PhotographerSecret"  # Artist
    exif[0x0131] = "ExifSoftwareTest"  # Software
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92, exif=exif.tobytes())
    return buf.getvalue()


def _make_png_rgba(width: int = 800, height: int = 450) -> bytes:
    img = Image.new("RGBA", (width, height), color=(140, 29, 36, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _prepare_temp_site_root(tmp: Path) -> Path:
    for filename in ("styles.css", "app.js", "CNAME", ".nojekyll", "robots.txt", "guia-editorial.html"):
        shutil.copy2(REPO_ROOT / filename, tmp / filename)
    (tmp / "articulos").mkdir(parents=True, exist_ok=True)
    (tmp / "regiones").mkdir(parents=True, exist_ok=True)
    (tmp / "data").mkdir(parents=True, exist_ok=True)
    (tmp / "assets" / "images" / "articles").mkdir(parents=True, exist_ok=True)
    (tmp / "assets" / "images" / "articles" / ".gitkeep").write_text("", encoding="utf-8")
    return tmp


class CC0ImagesPipelineTests(unittest.TestCase):
    def test_ingest_local_image_resizes_strips_exif_and_saves_webp(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = _prepare_temp_site_root(Path(tmpdir))
            src_jpg = tmp / "input_hormuz.jpg"
            src_jpg.write_bytes(_make_jpeg_with_exif(2400, 1200))

            result = ingest_image(
                input_source=str(src_jpg),
                slug="2026-12-06-ormuz-satelite",
                image_source="NASA Earth Observatory",
                image_license="public domain",
                image_alt="Vista satelital del estrecho de Ormuz y el golfo Pérsico.",
                image_origin_url="https://earthobservatory.nasa.gov/images/ormuz-example",
                repo_root=tmp,
                archive_dir=tmp / "archive",
            )

            out_path = Path(result["output_file"])
            self.assertEqual(out_path, tmp / "assets" / "images" / "articles" / "2026-12-06-ormuz-satelite.webp")
            self.assertTrue(out_path.is_file())
            self.assertEqual(result["width"], 1200)
            self.assertEqual(result["height"], 600)

            with Image.open(out_path) as webp_img:
                self.assertEqual(webp_img.format, "WEBP")
                self.assertEqual(webp_img.size, (1200, 600))
                self.assertEqual(len(webp_img.getexif()), 0)
                self.assertNotIn("exif", webp_img.info)

            meta = result["image"]
            self.assertEqual(meta["path"], "assets/images/articles/2026-12-06-ormuz-satelite.webp")
            self.assertEqual(meta["license"], "Public Domain")
            self.assertEqual(meta["source"], "NASA Earth Observatory")
            self.assertEqual(meta["alt"], "Vista satelital del estrecho de Ormuz y el golfo Pérsico.")
            self.assertEqual(meta["origin_url"], "https://earthobservatory.nasa.gov/images/ormuz-example")

    def test_ingest_remote_url_preserves_small_dimensions_and_defaults_origin_url(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = _prepare_temp_site_root(Path(tmpdir))
            png_bytes = _make_png_rgba(800, 450)
            remote_url = "https://upload.wikimedia.org/wikipedia/commons/example-map.png"

            def fake_opener(req, timeout=20):
                self.assertEqual(req.full_url, remote_url)
                return io.BytesIO(png_bytes)

            result = ingest_image(
                input_source=remote_url,
                slug="2026-12-06-mapa-mar-rojo",
                image_source="Wikimedia Commons",
                image_license="cc0",
                image_alt="Mapa cartográfico de rutas marítimas en el Mar Rojo.",
                repo_root=tmp,
                archive_dir=tmp / "archive",
                opener=fake_opener,
            )

            self.assertEqual(result["width"], 800)
            self.assertEqual(result["height"], 450)
            self.assertEqual(result["image"]["license"], "CC0")
            self.assertEqual(result["image"]["origin_url"], remote_url)

    def test_ingest_rejects_disallowed_license_empty_alt_bad_slug_and_archived_event(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = _prepare_temp_site_root(Path(tmpdir))
            src_jpg = tmp / "sample.jpg"
            src_jpg.write_bytes(_make_jpeg_with_exif(1000, 600))

            with self.assertRaises(ValueError):
                ingest_image(
                    input_source=str(src_jpg),
                    slug="2026-12-06-licencia-invalida",
                    image_source="Agencia Privada",
                    image_license="All Rights Reserved",
                    image_alt="Descripción válida",
                    image_origin_url="https://example.org/photo.jpg",
                    repo_root=tmp,
                )

            with self.assertRaises(ValueError):
                ingest_image(
                    input_source=str(src_jpg),
                    slug="2026-12-06-sin-alt",
                    image_source="Openverse",
                    image_license="CC0",
                    image_alt="   ",
                    image_origin_url="https://example.org/photo.jpg",
                    repo_root=tmp,
                )

            with self.assertRaises(ValueError):
                ingest_image(
                    input_source=str(src_jpg),
                    slug="../escape",
                    image_source="Openverse",
                    image_license="CC0",
                    image_alt="Texto alternativo",
                    image_origin_url="https://example.org/photo.jpg",
                    repo_root=tmp,
                )

            # --update-event jamás debe modificar ni resucitar un evento archivado
            store = ArchiveStore(tmp / "archive")
            arch_art = _sample_v2_article(
                slug="2026-12-06-nota-archivada-img",
                title="Nota archivada que no debe recibir imagen",
            )
            upsert_event_from_article(arch_art, store=store)
            ev = store.load_event_by_slug(arch_art["slug"])
            store.save_event(ev.model_copy(update={"editorial_status": "archived"}))

            with self.assertRaises(ValueError):
                ingest_image(
                    input_source=str(src_jpg),
                    slug=arch_art["slug"],
                    image_source="Openverse",
                    image_license="CC0",
                    image_alt="Intento sobre evento archivado",
                    image_origin_url="https://example.org/photo.jpg",
                    repo_root=tmp,
                    archive_dir=tmp / "archive",
                    update_event=True,
                )
            still_archived = store.load_event_by_slug(arch_art["slug"])
            self.assertEqual(still_archived.editorial_status, "archived")
            self.assertIsNone(still_archived.image)

    def test_valid_image_and_retrocompatible_no_image_end_to_end_pipeline(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = _prepare_temp_site_root(Path(tmpdir))
            archive_dir = tmp / "archive"
            data_file = tmp / "data" / "articles.json"
            dist_dir = tmp / "dist"
            store = ArchiveStore(archive_dir)

            # Crear eventos en español cubriendo lead (con imagen), 4 briefs y 2 tarjetas en latest
            # (una con imagen y otra sin imagen para retrocompatibilidad), más 1 evento archivado.
            lead_slug = "2026-12-10-estrecho-ormuz-satelite"
            card_img_slug = "2026-12-05-canal-suez-transito"
            legacy_no_img_slug = "2026-12-04-cumbre-diplomatica-sin-foto"
            archived_slug = "2026-12-03-nota-archivada-inmutable"

            articles = [
                _sample_v2_article(
                    slug=lead_slug,
                    title="Satélites documentan congestión de petroleros frente al estrecho de Ormuz",
                    region="oriente-medio",
                    region_label="Oriente Medio",
                    date="2026-12-10",
                ),
                _sample_v2_article(
                    slug="2026-12-09-despacho-breve-uno",
                    title="Despacho diplomático sobre comercio marítimo en el Indo-Pacífico",
                    region="indo-pacifico",
                    region_label="Indo-Pacífico",
                    date="2026-12-09",
                ),
                _sample_v2_article(
                    slug="2026-12-08-despacho-breve-dos",
                    title="Acuerdo de seguridad energética entre puertos del Atlántico",
                    region="norteamerica",
                    region_label="Norteamérica",
                    date="2026-12-08",
                ),
                _sample_v2_article(
                    slug="2026-12-07-despacho-breve-tres",
                    title="Reunión ministerial andina sobre corredores de minerales críticos",
                    region="america-latina",
                    region_label="América Latina",
                    date="2026-12-07",
                ),
                _sample_v2_article(
                    slug="2026-12-06-despacho-breve-cuatro",
                    title="Cooperación ferroviaria e infraestructura portuaria en África Occidental",
                    region="africa",
                    region_label="África",
                    date="2026-12-06",
                ),
                _sample_v2_article(
                    slug=card_img_slug,
                    title="Tránsito marítimo por el canal de Suez registra desvíos hacia África",
                    region="oriente-medio",
                    region_label="Oriente Medio",
                    date="2026-12-05",
                ),
                _sample_v2_article(
                    slug=legacy_no_img_slug,
                    title="Cumbre diplomática en Europa evalúa reservas energéticas conjuntas",
                    region="europa-eurasia",
                    region_label="Europa y Eurasia",
                    date="2026-12-04",
                ),
                _sample_v2_article(
                    slug=archived_slug,
                    title="Nota archivada excluida del sitio público",
                    region="global",
                    region_label="Agenda global",
                    date="2026-12-03",
                ),
            ]
            for art in articles:
                upsert_event_from_article(art, store=store)

            arch_ev = store.load_event_by_slug(archived_slug)
            store.save_event(arch_ev.model_copy(update={"editorial_status": "archived"}))

            # Ingestar imágenes WebP para lead_slug y card_img_slug actualizando archive/events/ y data/articles.json
            src_jpg = tmp / "source_photo.jpg"
            src_jpg.write_bytes(_make_jpeg_with_exif(1600, 900))

            ingest_image(
                input_source=str(src_jpg),
                slug=lead_slug,
                image_source="NASA Earth Observatory",
                image_license="Public Domain",
                image_alt="Imagen satelital del estrecho de Ormuz.",
                image_origin_url="https://earthobservatory.nasa.gov/images/hormuz",
                repo_root=tmp,
                archive_dir=archive_dir,
                articles_json=data_file,
                update_event=True,
            )
            ingest_image(
                input_source=str(src_jpg),
                slug=card_img_slug,
                image_source="DVIDS",
                image_license="PD-USGov",
                image_alt="Vista aérea del tráfico comercial en el canal de Suez.",
                image_origin_url="https://www.dvidshub.net/image/123456/suez",
                repo_root=tmp,
                archive_dir=archive_dir,
                articles_json=data_file,
                update_event=True,
            )

            # Un upsert posterior del pipeline RSS sin campo `image` debe preservar la imagen curada
            upsert_event_from_article(articles[0], store=store)
            lead_reloaded = store.load_event_by_slug(lead_slug)
            self.assertIsNotNone(lead_reloaded.image)
            self.assertEqual(lead_reloaded.image.path, f"assets/images/articles/{lead_slug}.webp")
            self.assertEqual(len(lead_reloaded.corrections), 1)
            self.assertEqual(lead_reloaded.corrections[0].field_changed, "image")

            # Reconstruir proyección data/articles.json: debe propagar `image`, omitirla donde no hay, excluir archived
            projected = rebuild_articles_projection(store=store, output_path=data_file)
            by_slug = {item["slug"]: item for item in projected}
            self.assertEqual(len(by_slug), 7)
            self.assertNotIn(archived_slug, by_slug)
            self.assertEqual(by_slug[lead_slug]["image"]["path"], f"assets/images/articles/{lead_slug}.webp")
            self.assertEqual(by_slug[card_img_slug]["image"]["license"], "PD-USGov")
            self.assertNotIn("image", by_slug[legacy_no_img_slug])
            self.assertEqual(validate_editorial.validate_articles(projected), [])

            # Renderizar sitio completo y compilar dist/
            renderer = SiteRenderer(root=tmp, build_version="imgver01")
            renderer.render_all(store, rebuild_articles=True)
            build_dist(tmp, dist_dir)

            # Verificar copia de assets/*.webp en dist/ y exclusión de .gitkeep
            self.assertTrue((dist_dir / "assets" / "images" / "articles" / f"{lead_slug}.webp").is_file())
            self.assertTrue((dist_dir / "assets" / "images" / "articles" / f"{card_img_slug}.webp").is_file())
            self.assertFalse((dist_dir / "assets" / "images" / "articles" / ".gitkeep").exists())

            # Verificar HTML de artículo CON imagen (hero sin lazy, con width/height/alt/decoding/?v=/atribución/OG)
            lead_art_html = (dist_dir / "articulos" / f"{lead_slug}.html").read_text(encoding="utf-8")
            self.assertIn(f'src="../assets/images/articles/{lead_slug}.webp?v=imgver01"', lead_art_html)
            self.assertIn('alt="Imagen satelital del estrecho de Ormuz."', lead_art_html)
            self.assertIn('width="1200"', lead_art_html)
            self.assertIn('height="675"', lead_art_html)
            self.assertIn('decoding="async"', lead_art_html)
            self.assertNotIn('loading="lazy"', lead_art_html)
            self.assertIn("NASA Earth Observatory", lead_art_html)
            self.assertIn("Public Domain", lead_art_html)
            self.assertIn(f'https://geopolitycs.com/assets/images/articles/{lead_slug}.webp', lead_art_html)

            # Verificar HTML de artículo SIN imagen (retrocompatibilidad sin <img> roto, mantiene og-image.png)
            no_img_html = (dist_dir / "articulos" / f"{legacy_no_img_slug}.html").read_text(encoding="utf-8")
            self.assertNotIn("<img", no_img_html)
            self.assertNotIn("article-hero-media", no_img_html)
            self.assertIn("https://geopolitycs.com/og-image.png", no_img_html)

            # Verificar portada (index.html): lead con hero y tarjeta con loading="lazy", sin foto con fallback .no-media
            index_html = (dist_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn(f'src="assets/images/articles/{lead_slug}.webp?v=imgver01"', index_html)
            self.assertIn(f'src="assets/images/articles/{card_img_slug}.webp?v=imgver01"', index_html)
            self.assertIn('loading="lazy"', index_html)
            self.assertIn("editorial-card has-media", index_html)
            self.assertIn("editorial-card no-media", index_html)

            # Verificar páginas regionales: oriente-medio tiene tarjetas con WebP + lazy; europa-eurasia sin <img>
            om_html = (dist_dir / "regiones" / "oriente-medio.html").read_text(encoding="utf-8")
            self.assertIn(f'src="../assets/images/articles/{card_img_slug}.webp?v=imgver01"', om_html)
            self.assertIn('loading="lazy"', om_html)
            self.assertIn("DVIDS · PD-USGov", om_html)

            eu_html = (dist_dir / "regiones" / "europa-eurasia.html").read_text(encoding="utf-8")
            self.assertNotIn("<img", eu_html)
            self.assertIn("editorial-card no-media", eu_html)

            # Verificar validadores CI en verde
            sync_errors, sync_stats = validate_archive_sync(
                archive_dir=archive_dir,
                articles_json=data_file,
                dist_root=dist_dir,
                repo_root=tmp,
            )
            self.assertEqual(sync_errors, [])
            self.assertEqual(sync_stats["with_image"], 2)
            self.assertEqual(
                validate_site(dist_dir, archive_dir=archive_dir, expected_version="imgver01"),
                [],
            )

    def test_validate_archive_sync_fails_on_missing_webp_disallowed_license_empty_alt_and_hotlink(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = _prepare_temp_site_root(Path(tmpdir))
            archive_dir = tmp / "archive"
            data_file = tmp / "data" / "articles.json"
            dist_dir = tmp / "dist"
            store = ArchiveStore(archive_dir)

            # Crear una imagen WebP real para los casos donde el archivo sí existe
            real_webp_rel = "assets/images/articles/2026-12-10-licencia-mala.webp"
            convert_bytes_to_clean_webp(
                _make_jpeg_with_exif(800, 450),
                tmp / real_webp_rel,
            )

            cases = [
                (
                    "2026-12-10-archivo-faltante",
                    EventImage(
                        path="assets/images/articles/2026-12-10-archivo-faltante.webp",
                        alt="Imagen que no existe en disco.",
                        source="Openverse",
                        license="CC0",
                        origin_url="https://openverse.org/image/missing",
                    ),
                ),
                (
                    "2026-12-10-licencia-mala",
                    EventImage(
                        path=real_webp_rel,
                        alt="Fotografía con licencia restringida.",
                        source="Agencia Comercial",
                        license="All Rights Reserved",
                        origin_url="https://example.org/restricted",
                    ),
                ),
                (
                    "2026-12-10-alt-vacio",
                    EventImage(
                        path=real_webp_rel,
                        alt="   ",
                        source="Openverse",
                        license="CC0",
                        origin_url="https://openverse.org/image/no-alt",
                    ),
                ),
                (
                    "2026-12-10-hotlink-externo",
                    EventImage(
                        path="https://cdn.example.org/photo.webp",
                        alt="Hotlink externo prohibido.",
                        source="Openverse",
                        license="CC0",
                        origin_url="https://cdn.example.org/photo.webp",
                    ),
                ),
            ]

            for slug, img_obj in cases:
                art = _sample_v2_article(slug=slug, title=f"Caso de prueba {slug}")
                upsert_event_from_article(art, store=store)
                ev = store.load_event_by_slug(slug)
                store.save_event(ev.model_copy(update={"image": img_obj}))

            projected = rebuild_articles_projection(store=store, output_path=data_file)
            SiteRenderer(root=tmp, build_version="badimg01").render_all(store, rebuild_articles=True)
            build_dist(tmp, dist_dir)

            # Incluso si falta el .webp en disco, el HTML no debe renderizar un <img> roto
            missing_html = (dist_dir / "articulos" / "2026-12-10-archivo-faltante.html").read_text(encoding="utf-8")
            self.assertNotIn("<img", missing_html)

            # validate_archive_sync debe detectar los 4 errores
            errors, _ = validate_archive_sync(
                archive_dir=archive_dir,
                articles_json=data_file,
                dist_root=dist_dir,
                repo_root=tmp,
            )
            joined = "\n".join(errors)
            self.assertIn("2026-12-10-archivo-faltante", joined)
            self.assertIn("falta el archivo WebP", joined)
            self.assertIn("2026-12-10-licencia-mala", joined)
            self.assertIn("lista blanca permitida", joined)
            self.assertIn("2026-12-10-alt-vacio", joined)
            self.assertIn("image.alt es obligatorio", joined)
            self.assertIn("2026-12-10-hotlink-externo", joined)
            self.assertIn("hotlinking externo", joined)

            # validate_editorial también debe marcar licencia, alt vacío y hotlink
            ed_errors = "\n".join(validate_editorial.validate_articles(projected))
            self.assertIn("2026-12-10-licencia-mala", ed_errors)
            self.assertIn("2026-12-10-alt-vacio", ed_errors)
            self.assertIn("2026-12-10-hotlink-externo", ed_errors)

    def test_all_whitelisted_licenses_pass_validation_and_missing_dist_image_fails(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = _prepare_temp_site_root(Path(tmpdir))
            archive_dir = tmp / "archive"
            data_file = tmp / "data" / "articles.json"
            dist_dir = tmp / "dist"
            store = ArchiveStore(archive_dir)

            first_slug = ""
            for idx, lic in enumerate(ALLOWED_IMAGE_LICENSES):
                slug = f"2026-12-11-licencia-{idx}"
                if not first_slug:
                    first_slug = slug
                webp_rel = f"assets/images/articles/{slug}.webp"
                convert_bytes_to_clean_webp(_make_jpeg_with_exif(640, 360), tmp / webp_rel)
                art = _sample_v2_article(slug=slug, title=f"Prueba licencia {lic}")
                art["image"] = {
                    "path": webp_rel,
                    "alt": f"Imagen verificada con licencia {lic}.",
                    "source": "Openverse",
                    "license": lic,
                    "origin_url": f"https://openverse.org/image/{idx}",
                }
                upsert_event_from_article(art, store=store)

            rebuild_articles_projection(store=store, output_path=data_file)
            SiteRenderer(root=tmp, build_version="licok001").render_all(store, rebuild_articles=True)
            build_dist(tmp, dist_dir)

            errors, stats = validate_archive_sync(
                archive_dir=archive_dir,
                articles_json=data_file,
                dist_root=dist_dir,
                repo_root=tmp,
            )
            self.assertEqual(errors, [])
            self.assertEqual(stats["with_image"], len(ALLOWED_IMAGE_LICENSES))

            # Si se elimina la imagen solo de dist/, validate_archive_sync debe fallar
            (dist_dir / "assets" / "images" / "articles" / f"{first_slug}.webp").unlink()
            dist_errors, _ = validate_archive_sync(
                archive_dir=archive_dir,
                articles_json=data_file,
                dist_root=dist_dir,
                repo_root=tmp,
            )
            self.assertTrue(any("falta la imagen pública en dist/" in e for e in dist_errors))


if __name__ == "__main__":
    unittest.main()
