#!/usr/bin/env python3
"""CLI unificado de Fase 1 para reconstruir el índice SQLite+FTS5 y compilar el sitio con Jinja2."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global import ARCHIVE_DIR, BUILD_DIR
from eje_global.archive.sqlite_index import SQLiteArchiveIndex
from eje_global.archive.store import ArchiveStore
from eje_global.build.renderer import SiteRenderer
from scripts.build_dist import build_dist


def main() -> int:
    parser = argparse.ArgumentParser(description="Construye el sitio EJE GLOBAL desde archive/ usando Jinja2 y SQLite.")
    parser.add_argument(
        "--rebuild-articles",
        action="store_true",
        help="Regenera también las páginas HTML existentes en articulos/",
    )
    parser.add_argument(
        "--dist",
        action="store_true",
        help="Ensambla además el artefacto público limpio en dist/",
    )
    args = parser.parse_args()

    store = ArchiveStore(ARCHIVE_DIR)
    sqlite_idx = SQLiteArchiveIndex(BUILD_DIR / "observatorio.sqlite")
    idx_stats = sqlite_idx.rebuild_from_store(store)
    print(f"[OK] Índice SQLite+FTS5 compilado: {idx_stats}")

    renderer = SiteRenderer(ROOT)
    build_stats = renderer.render_all(store, rebuild_articles=args.rebuild_articles)
    print(f"[OK] Sitio Jinja2 generado: {build_stats}")

    if args.dist:
        dest = build_dist(ROOT)
        print(f"[OK] Artefacto dist/ generado en {dest}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
