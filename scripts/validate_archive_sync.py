#!/usr/bin/env python3
"""Red de seguridad CI/deploy: valida sincronización estricta archive/events/ <-> data/articles.json <-> dist/."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global import ARCHIVE_DIR
from eje_global.ai.language import should_route_to_global
from eje_global.archive.store import ArchiveStore
from eje_global.image_affinity import load_affinity_config
from eje_global.images import validate_image_metadata


def validate_archive_sync(
    *,
    archive_dir: Path = ARCHIVE_DIR,
    articles_json: Path = ROOT / "data" / "articles.json",
    dist_root: Path | None = None,
    expected_cname: str = "geopolitycs.com",
    repo_root: Path | None = None,
) -> tuple[list[str], dict[str, int]]:
    """Valida la paridad entre archive/events/, data/articles.json y el artefacto dist/."""
    errors: list[str] = []
    active_repo_root = (
        Path(repo_root)
        if repo_root is not None
        else (ROOT if Path(archive_dir).resolve() == ARCHIVE_DIR.resolve() else Path(archive_dir).resolve().parent)
    )
    affinity_cfg_path = active_repo_root / "config" / "image_affinity.json"
    if affinity_cfg_path.is_file():
        try:
            load_affinity_config(affinity_cfg_path)
        except Exception as exc:
            errors.append(f"config/image_affinity.json inválido: {exc}")

    store = ArchiveStore(archive_dir)
    all_events = store.load_all_events()

    published_by_slug = {e.slug: e for e in all_events if e.editorial_status != "archived"}
    archived_by_slug = {e.slug: e for e in all_events if e.editorial_status == "archived"}
    published_ids = {e.event_id for e in published_by_slug.values()}
    archived_ids = {e.event_id for e in archived_by_slug.values()}

    if not published_by_slug:
        errors.append("No se encontraron eventos publicados en archive/events/.")

    # 0. Invariante de idioma -> Agenda Global dentro del archivo
    for slug, event in published_by_slug.items():
        if should_route_to_global(event.original_language) and not event.route_to_global:
            errors.append(
                f"Evento no-español '{slug}' (lang={event.original_language}) en archive/ sin route_to_global=True."
            )

    # 0b. Validación de imágenes locales WebP CC0 / Dominio Público en archive/events/
    events_with_image = 0
    for event in all_events:
        if event.image is None:
            continue
        events_with_image += 1
        errors.extend(
            validate_image_metadata(
                event.image,
                label=f"Evento '{event.slug}' en archive/events/",
                repo_root=active_repo_root,
                dist_root=dist_root,
                check_exists=True,
                check_dist=(event.editorial_status != "archived"),
            )
        )

    # 1. Paridad estricta con data/articles.json
    if not articles_json.is_file():
        errors.append(f"Falta proyección derivada {articles_json}.")
    else:
        raw = json.loads(articles_json.read_text(encoding="utf-8"))
        articles = raw if isinstance(raw, list) else raw.get("articles", [])
        articles_by_slug = {
            str(a.get("slug") or ""): a
            for a in articles
            if isinstance(a, dict) and a.get("slug")
        }
        json_slugs = set(articles_by_slug.keys())
        json_ids = {str(a.get("id") or "") for a in articles if isinstance(a, dict) and a.get("id")}

        orphans = sorted(json_slugs - set(published_by_slug.keys()) - set(archived_by_slug.keys()))
        if orphans:
            errors.append(
                f"Artículos en data/articles.json ausentes en archive/events/ (riesgo PR #20): {orphans[:10]}"
            )

        resurrected_slugs = sorted(json_slugs & set(archived_by_slug.keys()))
        if resurrected_slugs:
            errors.append(
                f"Artículos archivados resucitados en data/articles.json: {resurrected_slugs[:10]}"
            )

        resurrected_ids = sorted(json_ids & archived_ids)
        if resurrected_ids:
            errors.append(
                f"IDs archivados resucitados en data/articles.json: {resurrected_ids[:10]}"
            )

        missing_in_json = sorted(set(published_by_slug.keys()) - json_slugs)
        if missing_in_json:
            errors.append(
                f"Eventos publicados en archive/events/ faltantes en data/articles.json: {missing_in_json[:10]}"
            )

        # Paridad del bloque image entre archive/events/ y data/articles.json
        for slug, event in published_by_slug.items():
            json_entry = articles_by_slug.get(slug)
            if json_entry is None:
                continue
            json_img = json_entry.get("image")
            if event.image is not None:
                if not isinstance(json_img, dict) or json_img.get("path") != event.image.path:
                    errors.append(
                        f"Bloque image desincronizado en data/articles.json para '{slug}' "
                        f"(esperado '{event.image.path}')."
                    )
            elif json_img is not None:
                errors.append(
                    f"data/articles.json incluye campo image huérfano para '{slug}' ausente en archive/events/."
                )

    # 2. Validación del artefacto público dist/
    if dist_root is not None and dist_root.exists():
        cname_path = dist_root / "CNAME"
        if not cname_path.is_file():
            errors.append("Falta dist/CNAME (obligatorio para GitHub Pages en modo GitHub Actions).")
        elif cname_path.read_text(encoding="utf-8").strip() != expected_cname:
            errors.append(
                f"dist/CNAME ('{cname_path.read_text(encoding='utf-8').strip()}') no coincide con '{expected_cname}'."
            )

        nojekyll_path = dist_root / ".nojekyll"
        if not nojekyll_path.is_file():
            errors.append("Falta dist/.nojekyll.")

        sitemap_path = dist_root / "sitemap.xml"
        if not sitemap_path.is_file():
            errors.append("Falta dist/sitemap.xml.")
        else:
            sitemap_text = sitemap_path.read_text(encoding="utf-8")
            for archived_slug in sorted(archived_by_slug.keys()):
                if f"/articulos/{archived_slug}.html" in sitemap_text:
                    errors.append(
                        f"Evento archivado '{archived_slug}' filtrado en dist/sitemap.xml."
                    )
            for pub_slug in sorted(published_by_slug.keys()):
                if f"/articulos/{pub_slug}.html" not in sitemap_text:
                    errors.append(
                        f"Evento publicado '{pub_slug}' ausente en dist/sitemap.xml."
                    )

        dist_articles_dir = dist_root / "articulos"
        if not dist_articles_dir.is_dir():
            errors.append("Falta directorio dist/articulos/.")
        else:
            for pub_slug in sorted(published_by_slug.keys()):
                if not (dist_articles_dir / f"{pub_slug}.html").is_file():
                    errors.append(
                        f"Falta página HTML pública dist/articulos/{pub_slug}.html para evento en archive/."
                    )
            for archived_slug in sorted(archived_by_slug.keys()):
                if (dist_articles_dir / f"{archived_slug}.html").is_file():
                    errors.append(
                        f"Página HTML de evento archivado filtrada en dist/articulos/{archived_slug}.html."
                    )

    stats = {
        "published": len(published_by_slug),
        "archived": len(archived_by_slug),
        "published_ids": len(published_ids),
        "with_image": events_with_image,
    }
    return errors, stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Valida sincronización archive/events/ <-> data/articles.json <-> dist/."
    )
    parser.add_argument(
        "--archive-dir",
        type=Path,
        default=ARCHIVE_DIR,
        help="Directorio raíz de archive/ (contiene events/).",
    )
    parser.add_argument(
        "--articles-json",
        type=Path,
        default=ROOT / "data" / "articles.json",
        help="Ruta a la proyección data/articles.json.",
    )
    parser.add_argument(
        "--dist-root",
        type=Path,
        default=ROOT / "dist",
        help="Ruta al artefacto público dist/.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Directorio raíz del repositorio donde se resuelven las rutas image.path.",
    )
    parser.add_argument(
        "--expected-cname",
        default="geopolitycs.com",
        help="Dominio esperado en dist/CNAME.",
    )
    args = parser.parse_args()

    errors, stats = validate_archive_sync(
        archive_dir=args.archive_dir,
        articles_json=args.articles_json,
        dist_root=args.dist_root,
        expected_cname=args.expected_cname,
        repo_root=args.repo_root,
    )
    if errors:
        for err in errors:
            print(f"[ERROR] {err}", file=sys.stderr)
        return 1

    print(
        f"[OK] Sincronización verificada: {stats['published']} publicados, "
        f"{stats['archived']} archivados, {stats['with_image']} con imagen WebP, CNAME y dist/ consistentes."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
