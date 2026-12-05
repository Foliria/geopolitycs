#!/usr/bin/env python3
"""Valida cache busting en navegación interna, ruteo no-español a Agenda Global y cero duplicaciones."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global import ARCHIVE_DIR
from eje_global.ai.language import detect_item_language, should_route_to_global
from eje_global.archive.store import ArchiveStore
from eje_global.build.version import resolve_build_version


def _is_non_spanish_event(event) -> bool:
    if event.is_routed_to_global():
        return True
    lang = detect_item_language(event.headline, event.event_summary)
    return should_route_to_global(lang)


def validate_site(
    root: Path = ROOT,
    archive_dir: Path = ARCHIVE_DIR,
    expected_version: str | None = None,
) -> list[str]:
    """Verifica:
    1) Enlaces internos de menú/Portada llevan ?v=<build_version> (sin contaminar canonical ni artículos).
    2) 100% de notas con idioma != es aparecen en Agenda Global (regiones/global.html).
    3) Ninguna nota se duplica entre Portada, regiones y Agenda Global ni dentro de la Portada.
    """
    errors: list[str] = []
    version = expected_version or resolve_build_version(root)
    expected_suffix = f"?v={version}"

    html_pages: list[Path] = [
        root / "index.html",
        root / "puntos-criticos.html",
        root / "dossiers.html",
        root / "guia-editorial.html",
    ]
    regions_dir = root / "regiones"
    articles_dir = root / "articulos"
    if regions_dir.is_dir():
        html_pages.extend(sorted(regions_dir.glob("*.html")))
    if articles_dir.is_dir():
        html_pages.extend(sorted(articles_dir.glob("*.html")))

    for page in html_pages:
        if not page.is_file():
            continue
        content = page.read_text(encoding="utf-8")
        rel = str(page.relative_to(root)) if page.is_relative_to(root) else page.name

        nav_match = re.search(r'<nav[^>]*id="main-nav"[^>]*>(.*?)</nav>', content, re.DOTALL)
        if not nav_match:
            errors.append(f"{rel}: no se encontró <nav id=\"main-nav\">.")
        else:
            hrefs = re.findall(r'href="([^"]+)"', nav_match.group(1))
            if not hrefs:
                errors.append(f"{rel}: el menú #main-nav no contiene enlaces.")
            for href in hrefs:
                if not href.endswith(expected_suffix):
                    errors.append(
                        f"{rel}: enlace de menú sin parámetro de versión ({expected_suffix}): {href}"
                    )

        brand_match = re.search(r'<a[^>]*href="([^"]+)"[^>]*class="brand"', content)
        if brand_match and not brand_match.group(1).endswith(expected_suffix):
            errors.append(
                f"{rel}: enlace de marca (.brand) sin versión ({expected_suffix}): {brand_match.group(1)}"
            )

        canon = re.search(r'<link rel="canonical" href="([^"]+)"', content)
        if canon and "?v=" in canon.group(1):
            errors.append(f"{rel}: <link rel=\"canonical\"> no debe incluir ?v=: {canon.group(1)}")

        article_links_with_v = re.findall(r'href="[^"]*articulos/[^"]+\.html\?v=[^"]+"', content)
        if article_links_with_v:
            errors.append(f"{rel}: enlaces a artículos no deben incluir ?v=: {article_links_with_v[:2]}")

    sitemap_path = root / "sitemap.xml"
    if sitemap_path.is_file() and "?v=" in sitemap_path.read_text(encoding="utf-8"):
        errors.append("sitemap.xml: las URLs canónicas del sitemap no deben incluir ?v=.")

    # 2. Verificar ruteo de idioma != es a Agenda Global y cero duplicaciones entre vistas
    global_path = regions_dir / "global.html"
    index_path = root / "index.html"
    if not global_path.is_file() or not index_path.is_file():
        errors.append("Faltan index.html o regiones/global.html para validar el ruteo.")
        return errors

    global_html = global_path.read_text(encoding="utf-8")
    index_html = index_path.read_text(encoding="utf-8")

    global_slugs = set(re.findall(r'articulos/([^"/?#]+)\.html', global_html))
    index_card_slugs = re.findall(r'href="articulos/([^"/?#]+)\.html"', index_html)
    # En index.html el lead aparece en h1 y en botón "Leer análisis principal"; las tarjetas solo una vez en h3/btn
    index_h_slugs = re.findall(r'<h[13]><a href="articulos/([^"/?#]+)\.html">', index_html)
    if len(index_h_slugs) != len(set(index_h_slugs)):
        errors.append("index.html: se detectaron titulares de artículos duplicados dentro de la portada.")
    index_slugs = set(index_card_slugs)

    regional_slugs: dict[str, set[str]] = {}
    for reg_page in sorted(regions_dir.glob("*.html")):
        if reg_page.stem == "global":
            continue
        regional_slugs[reg_page.stem] = set(
            re.findall(r'articulos/([^"/?#]+)\.html', reg_page.read_text(encoding="utf-8"))
        )

    store = ArchiveStore(archive_dir)
    events = [e for e in store.load_all_events() if e.editorial_status != "archived"]
    for ev in events:
        if _is_non_spanish_event(ev):
            if ev.slug not in global_slugs:
                errors.append(
                    f"Ruteo idioma ({ev.original_language}): {ev.slug} falta en regiones/global.html."
                )
            if ev.slug in index_slugs:
                errors.append(
                    f"Duplicación: nota no-española {ev.slug} aparece en index.html además de Agenda Global."
                )
            for reg_key, slugs in regional_slugs.items():
                if ev.slug in slugs:
                    errors.append(
                        f"Duplicación: nota no-española {ev.slug} aparece en regiones/{reg_key}.html además de Agenda Global."
                    )
        else:
            expected_region = ev.primary_region
            if expected_region == "global":
                if ev.slug not in global_slugs:
                    errors.append(f"Nota en español de agenda global ausente en regiones/global.html: {ev.slug}")
            else:
                if ev.slug not in regional_slugs.get(expected_region, set()):
                    errors.append(
                        f"Nota en español ausente en su región ({expected_region}): {ev.slug}"
                    )
                if ev.slug in global_slugs:
                    errors.append(
                        f"Duplicación: nota en español {ev.slug} aparece en regiones/global.html además de {expected_region}."
                    )

    # 3. Cero solapamiento entre secciones regionales distintas o con Agenda Global
    region_keys = sorted(regional_slugs)
    for i, key_a in enumerate(region_keys):
        overlap_global = regional_slugs[key_a] & global_slugs
        if overlap_global:
            errors.append(f"Duplicación entre regiones/{key_a}.html y Agenda Global: {sorted(overlap_global)}")
        for key_b in region_keys[i + 1 :]:
            overlap = regional_slugs[key_a] & regional_slugs[key_b]
            if overlap:
                errors.append(f"Duplicación entre regiones/{key_a}.html y regiones/{key_b}.html: {sorted(overlap)}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Valida cache busting de navegación, ruteo de idioma a Agenda Global y cero duplicaciones."
    )
    parser.add_argument("--root", type=Path, default=ROOT, help="Directorio raíz del sitio compilado (p. ej. . o dist/)")
    parser.add_argument("--archive", type=Path, default=ARCHIVE_DIR, help="Directorio archive/ a contrastar")
    parser.add_argument("--expected-version", default=None, help="Versión esperada ?v=<ver> (por defecto resolve_build_version)")
    args = parser.parse_args()

    errors = validate_site(
        root=args.root,
        archive_dir=args.archive,
        expected_version=args.expected_version,
    )
    if errors:
        for err in errors:
            print(f"[ERROR] {err}")
        return 1
    ver = args.expected_version or resolve_build_version(args.root)
    print(f"[OK] Navegación (?v={ver}), ruteo no-español a Agenda Global y cero duplicaciones verificados en {args.root}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
