#!/usr/bin/env python3
"""Genera un resumen editorial legible en Markdown para revisar Pull Requests en GitHub sin abrir JSON/HTML."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global.ai.validator_stage9 import (
    DETERMINISTIC_PREDICTION_RE,
    TRUNCATED_ELLIPSIS_RE,
    _norm_basic,
    detect_attachment_chips,
    detect_internal_leaks,
    detect_llm_cliches,
    is_robotic_rss_article,
)
from eje_global.image_affinity import build_event_affinity_profile

COMMENT_MARKER = "<!-- eje-global-editorial-preview -->"


def _run_git(args: list[str], cwd: Path = ROOT) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return ""
    return proc.stdout


def detect_changed_files(base_ref: str, cwd: Path = ROOT) -> list[tuple[str, str]]:
    """Devuelve lista de (status, path) para archivos cambiados respecto a base_ref."""
    out = _run_git(["diff", "--name-status", f"{base_ref}...HEAD"], cwd=cwd)
    if not out.strip():
        out = _run_git(["diff", "--name-status", base_ref, "HEAD"], cwd=cwd)
    results: list[tuple[str, str]] = []
    for line in out.splitlines():
        parts = line.strip().split("\t")
        if len(parts) >= 2:
            status = parts[0][0]
            rel_path = parts[-1]
            results.append((status, rel_path))
    return results


def _audit_event_dict(event: dict[str, Any]) -> tuple[bool, list[str]]:
    body = [str(p) for p in (event.get("body") or [])]
    robotic = is_robotic_rss_article(
        schema_version=event.get("schema_version"),
        informative_summary=event.get("informative_summary"),
        excerpt=event.get("event_summary"),
        body=body,
    )
    alerts: list[str] = []
    joined = "\n".join(
        [str(event.get("headline") or ""), str(event.get("event_summary") or ""), *body]
    )
    leaks = detect_internal_leaks(joined)
    if leaks:
        alerts.append(f"fugas internas ({', '.join(leaks[:2])})")
    cliches = detect_llm_cliches(joined)
    if cliches:
        alerts.append(f"clichés LLM ({', '.join(cliches[:2])})")
    chips = detect_attachment_chips(joined)
    if chips:
        alerts.append(f"chips adjunto ({', '.join(chips[:2])})")
    det = DETERMINISTIC_PREDICTION_RE.findall(_norm_basic(joined))
    if det:
        alerts.append("lenguaje predictivo determinista")
    if TRUNCATED_ELLIPSIS_RE.search(str(event.get("headline") or "")):
        alerts.append("titular truncado")
    return robotic, alerts


def build_editorial_pr_summary(
    *,
    base_ref: str = "origin/main",
    cwd: Path = ROOT,
    changed_files: list[tuple[str, str]] | None = None,
    max_items: int = 35,
) -> str:
    """Construye un comentario Markdown limpio y navegable para revisar cambios editoriales en GitHub."""
    changes = changed_files if changed_files is not None else detect_changed_files(base_ref, cwd=cwd)

    event_entries: list[tuple[str, dict[str, Any]]] = []
    dossier_md_paths: list[tuple[str, str]] = []
    code_or_doc_changes: list[str] = []

    for status, rel_path in changes:
        if rel_path.startswith("archive/events/") and rel_path.endswith(".json") and status in {"A", "M"}:
            abs_path = cwd / rel_path
            if abs_path.is_file():
                try:
                    data = json.loads(abs_path.read_text(encoding="utf-8"))
                    event_entries.append((status, data))
                except (OSError, ValueError):
                    pass
        elif rel_path.startswith("contenido/dossiers/") and rel_path.endswith(".md"):
            dossier_md_paths.append((status, rel_path))
        elif not rel_path.startswith(("articulos/", "regiones/")) and rel_path not in {
            "data/articles.json",
            "index.html",
            "dossiers.html",
            "puntos-criticos.html",
            "guia-editorial.html",
            "404.html",
            "sitemap.xml",
            "404.html",
        }:
            code_or_doc_changes.append(rel_path)

    new_pub = []
    upd_pub = []
    archived_items = []
    robotic_count = 0
    with_image_count = 0
    alert_items: list[str] = []

    for status, ev in event_entries:
        if ev.get("editorial_status") == "archived":
            archived_items.append(ev)
            continue
        if status == "A":
            new_pub.append(ev)
        else:
            upd_pub.append(ev)
        if isinstance(ev.get("image"), dict) and ev["image"].get("path"):
            with_image_count += 1
        is_rob, alerts = _audit_event_dict(ev)
        if is_rob:
            robotic_count += 1
        if alerts:
            alert_items.append(f"`{ev.get('slug', '?')}`: {'; '.join(alerts)}")

    lines: list[str] = [
        COMMENT_MARKER,
        "## Vista Editorial del Pull Request — EJE GLOBAL",
        "",
        "Resumen automático en texto limpio para revisar el contenido sin abrir archivos JSON ni HTML.",
        "",
        "| Indicador | Cantidad |",
        "| :--- | :---: |",
        f"| Fichas nuevas publicadas | **{len(new_pub)}** |",
        f"| Fichas actualizadas | **{len(upd_pub)}** |",
        f"| Fichas con imagen WebP CC0/PD | **{with_image_count}** |",
        f"| Fichas archivadas (inmutables) | **{len(archived_items)}** |",
        f"| Archivos de dossier (`contenido/dossiers/`) | **{len(dossier_md_paths)}** |",
        f"| Borradores robóticos RSS detectados en este PR | **{robotic_count}** |",
        f"| Alertas de estilo Etapa 9 en este PR | **{len(alert_items)}** |",
        "",
    ]

    if alert_items:
        lines.append("> [!WARNING]")
        lines.append("> Se detectaron alertas de estilo en este PR:")
        for item in alert_items[:15]:
            lines.append(f"> - {item}")
        lines.append("")
    elif event_entries:
        lines.append("> [!TIP]")
        lines.append("> Todas las fichas publicadas de este PR pasan el control de prosa periodística Etapa 9 sin alertas.")
        lines.append("")

    if dossier_md_paths:
        lines.append("### Dossiers modificados (`contenido/dossiers/`)")
        for st, p in dossier_md_paths:
            label = "Nuevo" if st == "A" else ("Eliminado" if st == "D" else "Editado")
            lines.append(f"- **{label}:** `{p}`")
        lines.append("")

    review_queue: list[tuple[str, dict[str, Any]]] = [
        ("Nueva", ev) for ev in new_pub
    ] + [
        ("Actualizada", ev) for ev in upd_pub
    ]

    if review_queue:
        lines.append(f"### Lectura rápida de fichas ({len(review_queue)})")
        lines.append("")
        open_attr = " open" if len(review_queue) <= 8 else ""
        for idx, (tag, ev) in enumerate(review_queue[:max_items], 1):
            headline = str(ev.get("headline") or ev.get("slug") or "Sin titular")
            slug = str(ev.get("slug") or "")
            summary = str(ev.get("event_summary") or "")
            region_label = str(ev.get("region_label") or ev.get("primary_region") or "")
            event_date = str(ev.get("event_date") or "")
            lang = str(ev.get("original_language") or "es")
            is_global = bool(ev.get("route_to_global")) or lang != "es"
            route_txt = "Agenda global" if is_global else f"Portada + {region_label}"
            kind = "Dossier" if ev.get("is_dossier") else tag
            body = [str(p) for p in (ev.get("body") or [])]
            word_count = sum(len(p.split()) for p in body)
            sources = ev.get("sources") or []
            ev_image = ev.get("image") if isinstance(ev.get("image"), dict) else None

            lines.append(f"<details{open_attr}>")
            lines.append(
                f"<summary><strong>{idx}. [{kind}] {headline}</strong> — {route_txt} · {event_date} · {word_count} pal. · {len(sources)} fuentes</summary>"
            )
            lines.append("")
            if summary:
                lines.append(f"**Resumen:** {summary}")
                lines.append("")
            if ev_image and ev_image.get("path"):
                img_src = str(ev_image.get("source") or "Dominio público")
                img_lic = str(ev_image.get("license") or "")
                img_alt = str(ev_image.get("alt") or "")
                lines.append(
                    f"**Imagen WebP:** `{ev_image['path']}` ({img_src}"
                    f"{f' · {img_lic}' if img_lic else ''}) — *{img_alt}*"
                )
                lines.append("")
            elif slug:
                try:
                    affinity = build_event_affinity_profile(ev)
                    queries_str = " | ".join(f"`{q}`" for q in affinity.queries[:2])
                except Exception:
                    queries_str = ""
                hint = f" · Consultas sugeridas: {queries_str}" if queries_str else ""
                lines.append(
                    f"**Imagen WebP:** Sin imagen (fallback CSS){hint} · "
                    f"Sugerir: `python scripts/ingest_image.py --suggest --slug {slug}`"
                )
                lines.append("")
            for para in body:
                lines.append(para)
                lines.append("")
            if sources:
                lines.append("**Fuentes verificadas:**")
                for src in sources:
                    name = str(src.get("publisher_name") or src.get("medio") or "Fuente")
                    url = str(src.get("url") or "")
                    orig_title = str(src.get("original_title") or src.get("titular") or "").strip()
                    suffix = f" — *{orig_title}*" if orig_title else ""
                    if url:
                        lines.append(f"- [{name}]({url}){suffix}")
                    else:
                        lines.append(f"- {name}{suffix}")
                lines.append("")
            lines.append("</details>")
            lines.append("")

        if len(review_queue) > max_items:
            lines.append(
                f"*Se muestran las primeras {max_items} fichas de {len(review_queue)} para mantener el comentario ágil.*"
            )
            lines.append("")

    if archived_items:
        lines.append("### Fichas archivadas en este PR")
        for ev in archived_items:
            lines.append(f"- `{ev.get('slug')}` — {ev.get('headline')}")
        lines.append("")

    if not event_entries and not dossier_md_paths:
        lines.append("### Cambios técnicos o documentales")
        if code_or_doc_changes:
            for p in code_or_doc_changes[:25]:
                lines.append(f"- `{p}`")
        else:
            lines.append("- Sin cambios editoriales nuevos en `archive/events/` ni en `contenido/dossiers/`.")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera vista previa editorial en Markdown para un Pull Request.")
    parser.add_argument("--base", default="origin/main", help="Referencia git base (por defecto origin/main).")
    parser.add_argument("--output", type=Path, default=None, help="Ruta opcional para guardar el Markdown.")
    args = parser.parse_args()

    markdown = build_editorial_pr_summary(base_ref=args.base)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(markdown, encoding="utf-8")
    else:
        print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
