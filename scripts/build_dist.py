#!/usr/bin/env python3
"""Ensambla el artefacto público limpio en dist/ para despliegue en GitHub Pages.

Copia exclusivamente archivos públicos del portal y verifica que ningún archivo
interno (scripts/, tests/, borradores/, data/, .github/, EDITORIAL.md, README.md)
se incluya en la superficie pública.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PUBLIC_FILES = (
    "index.html",
    "puntos-criticos.html",
    "dossiers.html",
    "guia-editorial.html",
    "404.html",
    "styles.css",
    "app.js",
    "CNAME",
    ".nojekyll",
    "robots.txt",
    "sitemap.xml",
)

OPTIONAL_PUBLIC_FILES = (
    "favicon.svg",
    "og-image.png",
)

PUBLIC_DIRS = (
    "regiones",
    "articulos",
)

OPTIONAL_PUBLIC_DIRS = (
    "assets",
)

FORBIDDEN_ENTRIES = (
    "scripts",
    "tests",
    "borradores",
    "data",
    "archive",
    "config",
    "eje_global",
    "templates",
    "prompts",
    "build",
    "requirements.txt",
    ".github",
    "EDITORIAL.md",
    "README.md",
)


def build_dist(root: Path = ROOT, output_dir: Path | None = None) -> Path:
    dest = output_dir or (root / "dist")
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)

    missing: list[str] = []
    for filename in PUBLIC_FILES:
        src = root / filename
        if not src.is_file():
            missing.append(filename)
            continue
        shutil.copy2(src, dest / filename)

    for filename in OPTIONAL_PUBLIC_FILES:
        src = root / filename
        if src.is_file():
            shutil.copy2(src, dest / filename)

    for dirname in PUBLIC_DIRS:
        src_dir = root / dirname
        if not src_dir.is_dir():
            missing.append(f"{dirname}/")
            continue
        shutil.copytree(src_dir, dest / dirname)

    for dirname in OPTIONAL_PUBLIC_DIRS:
        src_dir = root / dirname
        if src_dir.is_dir():
            shutil.copytree(
                src_dir,
                dest / dirname,
                ignore=shutil.ignore_patterns(".gitkeep", ".DS_Store"),
            )

    if missing:
        raise FileNotFoundError(
            f"Faltan archivos o directorios públicos requeridos para dist/: {', '.join(missing)}"
        )

    leaked = [entry for entry in FORBIDDEN_ENTRIES if (dest / entry).exists()]
    if leaked:
        raise RuntimeError(
            f"Se detectaron artefactos internos dentro de dist/: {', '.join(leaked)}"
        )

    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description="Construye la carpeta pública dist/ para GitHub Pages.")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "dist",
        help="Directorio de salida (por defecto: dist/)",
    )
    args = parser.parse_args()
    dest = build_dist(ROOT, args.output)
    html_count = len(list(dest.rglob("*.html")))
    print(f"[OK] Artefacto público ensamblado en {dest} ({html_count} páginas HTML).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
