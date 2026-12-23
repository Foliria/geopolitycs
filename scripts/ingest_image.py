#!/usr/bin/env python3
"""Ingesta determinista y auditable de imágenes CC0 / Dominio Público en formato WebP.

Convierte una imagen local o descargada desde una URL directa (uso manual puntual)
a WebP optimizado (ancho máximo 1200px, calidad 80-82, sin metadatos EXIF), la guarda
en `assets/images/articles/<slug>.webp` y genera el bloque de metadatos `image`
compatible con `archive/events/`.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global import ARCHIVE_DIR
from eje_global.archive.store import ArchiveStore
from eje_global.archive.writer import rebuild_articles_projection
from eje_global.build.renderer import SiteRenderer
from eje_global.images import (
    ALLOWED_IMAGE_LICENSES,
    ARTICLES_IMAGES_REL_DIR,
    DEFAULT_MAX_WIDTH,
    DEFAULT_WEBP_QUALITY,
    MAX_DOWNLOAD_BYTES,
    convert_bytes_to_clean_webp,
    is_valid_http_url,
    normalize_license,
    sanitize_slug,
)
from eje_global.schemas.models import CorrectionLog, EventImage


def _load_input_bytes(
    input_source: str,
    *,
    opener=None,
    timeout: int = 20,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
) -> tuple[bytes, bool]:
    """Lee bytes desde un archivo local o una URL http(s) directa con límite de tamaño."""
    source_str = (input_source or "").strip()
    if not source_str:
        raise ValueError("Debe indicar una ruta de archivo local o una URL http(s) directa.")

    if is_valid_http_url(source_str):
        req = urllib.request.Request(
            source_str,
            headers={
                "User-Agent": "EjeGlobalImageIngest/1.0 (+https://geopolitycs.com/)",
            },
            method="GET",
        )
        fetch = opener or urllib.request.urlopen
        with fetch(req, timeout=timeout) as response:
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = response.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(
                        f"La imagen remota excede el límite máximo permitido ({max_bytes} bytes)."
                    )
                chunks.append(chunk)
        return b"".join(chunks), True

    if "://" in source_str:
        raise ValueError(
            f"Esquema de URL no soportado en '{source_str}'. Use un archivo local o http(s)://."
        )

    local_path = Path(source_str).expanduser()
    if not local_path.is_file():
        raise FileNotFoundError(f"No se encontró el archivo de imagen local: {local_path}")
    return local_path.read_bytes(), False


def _resolve_target_event_and_slug(
    *,
    slug: str | None,
    event_id: str | None,
    archive_dir: Path,
) -> tuple[str, Any | None]:
    """Resuelve el slug canónico a partir de `--slug` y/o `--event-id`."""
    store = ArchiveStore(archive_dir)
    matched_event = None
    if event_id:
        matched_event = store.load_event_by_id(event_id.strip())
        if matched_event is None and not slug:
            raise FileNotFoundError(f"No se encontró ningún evento con ID '{event_id}' en {archive_dir}.")
    if matched_event is None and slug:
        matched_event = store.load_event_by_slug(slug.strip())

    resolved_slug = slug.strip() if slug else (matched_event.slug if matched_event is not None else "")
    if not resolved_slug:
        raise ValueError("Debe especificar --slug o --event-id.")
    if matched_event is not None and slug and matched_event.slug != resolved_slug:
        raise ValueError(
            f"El --slug ('{resolved_slug}') no coincide con el slug del evento '{matched_event.event_id}' "
            f"('{matched_event.slug}')."
        )
    return sanitize_slug(resolved_slug), matched_event


def ingest_image(
    *,
    input_source: str,
    slug: str | None = None,
    event_id: str | None = None,
    image_source: str,
    image_license: str,
    image_alt: str,
    image_origin_url: str = "",
    max_width: int = DEFAULT_MAX_WIDTH,
    quality: int = DEFAULT_WEBP_QUALITY,
    repo_root: Path = ROOT,
    output_dir: Path | None = None,
    archive_dir: Path | None = None,
    articles_json: Path | None = None,
    update_event: bool = False,
    rebuild_html: bool = False,
    author: str = "@ingest_image",
    opener=None,
) -> dict[str, Any]:
    """Procesa una imagen a WebP limpio en `assets/images/articles/<slug>.webp` y devuelve su bloque JSON."""
    repo_root = Path(repo_root)
    active_archive = Path(archive_dir) if archive_dir is not None else (repo_root / "archive")
    active_output_dir = (
        Path(output_dir) if output_dir is not None else (repo_root / ARTICLES_IMAGES_REL_DIR)
    )
    active_articles_json = (
        Path(articles_json) if articles_json is not None else (repo_root / "data" / "articles.json")
    )

    canonical_license = normalize_license(image_license)
    cleaned_source = (image_source or "").strip()
    if not cleaned_source:
        raise ValueError("El parámetro --source (image_source) es obligatorio y no puede estar vacío.")

    cleaned_alt = (image_alt or "").strip()
    if not cleaned_alt:
        raise ValueError("El parámetro --alt (image_alt) es obligatorio y no puede estar vacío.")

    raw_bytes, is_remote = _load_input_bytes(input_source, opener=opener)
    cleaned_origin_url = (image_origin_url or "").strip()
    if not cleaned_origin_url and is_remote:
        cleaned_origin_url = input_source.strip()
    if not is_valid_http_url(cleaned_origin_url):
        raise ValueError(
            "El parámetro --origin-url (image_origin_url) debe ser una URL http(s) válida y auditable."
        )

    resolved_slug, matched_event = _resolve_target_event_and_slug(
        slug=slug,
        event_id=event_id,
        archive_dir=active_archive,
    )

    if update_event:
        if matched_event is None:
            raise FileNotFoundError(
                f"No se encontró el evento ('{event_id or resolved_slug}') en {active_archive}/events/ "
                "para --update-event."
            )
        if matched_event.editorial_status == "archived":
            raise ValueError(
                f"El evento '{matched_event.slug}' está archivado; no se permite modificarlo ni resucitarlo."
            )

    dest_file = active_output_dir / f"{resolved_slug}.webp"
    width, height = convert_bytes_to_clean_webp(
        raw_bytes,
        dest_file,
        max_width=max_width,
        quality=quality,
    )

    try:
        rel_path = dest_file.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        rel_path = f"{ARTICLES_IMAGES_REL_DIR}/{resolved_slug}.webp"

    image_record = EventImage(
        path=rel_path,
        alt=cleaned_alt,
        source=cleaned_source,
        license=canonical_license,
        origin_url=cleaned_origin_url,
        width=width,
        height=height,
    )
    image_payload = image_record.model_dump(mode="json", exclude_none=True)

    updated_event_path: Path | None = None
    if update_event and matched_event is not None:
        store = ArchiveStore(active_archive)
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        before_path = matched_event.image.path if matched_event.image else "(sin imagen)"
        correction = CorrectionLog(
            correction_id=f"cor_img_{matched_event.event_id[:12]}_{len(matched_event.corrections) + 1}",
            event_id=matched_event.event_id,
            date_utc=now_iso,
            correction_type="editorial",
            field_changed="image",
            before_summary=before_path,
            after_summary=f"{rel_path} ({cleaned_source} · {canonical_license})",
            reason="Incorporación de imagen local WebP con licencia CC0 / Dominio Público.",
            author=author,
        )
        updated_event = matched_event.model_copy(
            update={
                "image": image_record,
                "updated_at": now_iso,
                "corrections": [*matched_event.corrections, correction],
            }
        )
        updated_event_path = store.save_event(updated_event)
        rebuild_articles_projection(
            store=store,
            archive_dir=active_archive,
            output_path=active_articles_json,
        )
        if rebuild_html:
            renderer = SiteRenderer(root=repo_root)
            renderer.render_all(store, rebuild_articles=False, refresh_slugs={resolved_slug})

    return {
        "slug": resolved_slug,
        "output_file": str(dest_file),
        "width": width,
        "height": height,
        "bytes": dest_file.stat().st_size,
        "image": image_payload,
        "updated_event_path": str(updated_event_path) if updated_event_path else None,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    allowed_str = ", ".join(ALLOWED_IMAGE_LICENSES)
    parser = argparse.ArgumentParser(
        description=(
            "Convierte una imagen local o URL directa CC0 / Dominio Público a WebP "
            "optimizado (<=1200px, sin EXIF) en assets/images/articles/<slug>.webp."
        )
    )
    parser.add_argument(
        "input_source",
        help="Ruta a archivo de imagen local o URL http(s) directa para descarga puntual.",
    )
    parser.add_argument(
        "--slug",
        default=None,
        help="Slug del evento (el archivo final se guardará como <slug>.webp).",
    )
    parser.add_argument(
        "--event-id",
        default=None,
        help="ID del evento en archive/events/ (resuelve el slug automáticamente si se omite --slug).",
    )
    parser.add_argument(
        "--source",
        "--image-source",
        dest="image_source",
        required=True,
        help="Fuente editorial (ej. 'NASA Earth Observatory', 'DVIDS', 'Wikimedia Commons', 'Openverse').",
    )
    parser.add_argument(
        "--license",
        "--image-license",
        dest="image_license",
        required=True,
        help=f"Licencia en lista blanca ({allowed_str}).",
    )
    parser.add_argument(
        "--alt",
        "--image-alt",
        dest="image_alt",
        required=True,
        help="Texto alternativo descriptivo y conciso (obligatorio).",
    )
    parser.add_argument(
        "--origin-url",
        "--image-origin-url",
        dest="image_origin_url",
        default="",
        help="URL auditable de origen de la imagen (si input_source es URL, puede omitirse para reutilizarla).",
    )
    parser.add_argument(
        "--max-width",
        type=int,
        default=DEFAULT_MAX_WIDTH,
        help=f"Ancho máximo preservando relación de aspecto (por defecto: {DEFAULT_MAX_WIDTH}).",
    )
    parser.add_argument(
        "--quality",
        type=int,
        default=DEFAULT_WEBP_QUALITY,
        help=f"Calidad WebP 1-100 (recomendado 80-82; por defecto: {DEFAULT_WEBP_QUALITY}).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help=f"Directorio de salida (por defecto: {ARTICLES_IMAGES_REL_DIR}/).",
    )
    parser.add_argument(
        "--archive-dir",
        type=Path,
        default=ARCHIVE_DIR,
        help="Directorio raíz de archive/.",
    )
    parser.add_argument(
        "--update-event",
        action="store_true",
        help="Adjunta el bloque `image` al evento en archive/events/ con CorrectionLog y sincroniza data/articles.json.",
    )
    parser.add_argument(
        "--rebuild-html",
        action="store_true",
        help="Usado con --update-event: recompila además la página del artículo y los listados HTML.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        result = ingest_image(
            input_source=args.input_source,
            slug=args.slug,
            event_id=args.event_id,
            image_source=args.image_source,
            image_license=args.image_license,
            image_alt=args.image_alt,
            image_origin_url=args.image_origin_url,
            max_width=args.max_width,
            quality=args.quality,
            output_dir=args.output_dir,
            archive_dir=args.archive_dir,
            update_event=args.update_event,
            rebuild_html=args.rebuild_html,
        )
    except (ValueError, FileNotFoundError, urllib.error.URLError, OSError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    print(
        f"[OK] Imagen WebP generada en {result['output_file']} "
        f"({result['width']}x{result['height']}, {result['bytes']} bytes, EXIF eliminado)."
    )
    if result["updated_event_path"]:
        print(f"[OK] Evento actualizado en {result['updated_event_path']} y data/articles.json sincronizado.")
    print(json.dumps({"image": result["image"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
