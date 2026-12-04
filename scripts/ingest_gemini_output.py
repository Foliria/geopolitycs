#!/usr/bin/env python3
"""Valida (Etapa 9), archiva (Etapa 11) y compila (Etapa 10) la salida JSON generada por Gemini sin API."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global.ai.gemini_workspace import ingest_gemini_output
from scripts.build_dist import build_dist


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Ingesta y valida con Etapa 9 el archivo JSON generado por Gemini."
    )
    parser.add_argument("output_json", type=Path, help="Ruta al JSON generado por Gemini.")
    parser.add_argument(
        "--batch",
        type=Path,
        default=None,
        help="Ruta al *-gemini-batch.json de entrada para verificar trazabilidad cerrada de URLs.",
    )
    parser.add_argument(
        "--dist",
        action="store_true",
        help="Reensambla además el artefacto público dist/ tras la ingesta.",
    )
    args = parser.parse_args()

    result = ingest_gemini_output(
        args.output_json,
        batch_json_path=args.batch,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))

    if args.dist:
        dest = build_dist(ROOT)
        print(f"[OK] dist/ actualizado en {dest}")

    if result["blocked_by_stage9"]:
        print(
            f"[WARN] {len(result['blocked_by_stage9'])} ficha(s) bloqueada(s) por Etapa 9 "
            "(ver blocking_issues arriba).",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
