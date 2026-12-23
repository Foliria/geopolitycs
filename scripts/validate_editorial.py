#!/usr/bin/env python3
"""Validate article metadata and report source-link availability."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlparse, urlsplit, urlunsplit
from uuid import UUID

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
from eje_global.images import validate_image_metadata

DATA_FILE = ROOT / "data" / "articles.json"
GUIDE_FILE = ROOT / "guia-editorial.html"
SITEMAP_FILE = ROOT / "sitemap.xml"
SOURCE_TYPES = {
    "agencia",
    "cable",
    "medio-primario",
    "medio-secundario",
    "comunicado-oficial",
    "otro",
}


def _source_records(article: dict) -> list[dict]:
    sources = article.get("sources")
    records = (
        [source for source in sources if isinstance(source, dict)]
        if isinstance(sources, list)
        else []
    )
    if not any(source.get("url") for source in records) and article.get("source_url"):
        fallback = {
            "url": article["source_url"],
            "medio": article.get("source_name", ""),
        }
        records.append(fallback)
    return records


def validate_articles(articles: list[dict]) -> list[str]:
    errors = []
    required = ("slug", "title", "excerpt", "region", "date", "body")
    for index, article in enumerate(articles):
        label = article.get("slug") or f"artículo #{index + 1}"
        for field in required:
            if not article.get(field):
                errors.append(f"{label}: falta el campo requerido {field}.")
        if not isinstance(article.get("body"), list):
            errors.append(f"{label}: body debe ser una lista.")
        if article.get("image") is not None:
            errors.extend(
                validate_image_metadata(
                    article.get("image"),
                    label=label,
                    check_exists=False,
                )
            )

        schema_version = article.get("editorial_schema_version")
        if schema_version not in {1, 2}:
            continue

        if schema_version == 2:
            for field in (
                "id", "fecha_publicacion", "categoria_geopolitica",
                "region_principal", "actores_clave", "nivel_triangulacion",
                "resumen_neutral",
            ):
                if field not in article:
                    errors.append(f"{label}: falta el metadato requerido {field}.")
            if article.get("resumen_neutral") is not None and not isinstance(
                article.get("resumen_neutral"), str
            ):
                errors.append(f"{label}: resumen_neutral debe ser texto o null.")
            try:
                UUID(str(article.get("id", "")))
            except (ValueError, TypeError, AttributeError):
                errors.append(f"{label}: id debe ser un UUID válido.")
            if article.get("fecha_publicacion") is not None:
                try:
                    datetime.fromisoformat(
                        str(article["fecha_publicacion"]).replace("Z", "+00:00")
                    )
                except (ValueError, TypeError):
                    errors.append(f"{label}: fecha_publicacion debe ser una fecha ISO 8601.")
            if not isinstance(article.get("categoria_geopolitica"), list):
                errors.append(f"{label}: categoria_geopolitica debe ser una lista.")
            if not isinstance(article.get("actores_clave"), list):
                errors.append(f"{label}: actores_clave debe ser una lista.")
            if article.get("nivel_triangulacion") not in {"Alto", "Medio", "Bajo"}:
                errors.append(f"{label}: nivel_triangulacion no reconocido.")
            if not article.get("region_principal"):
                errors.append(f"{label}: region_principal no puede estar vacía.")

        if not article.get("selection_reason"):
            errors.append(f"{label}: falta selection_reason.")
        if article.get("editorial_review_required") is not True:
            errors.append(f"{label}: debe requerir revisión editorial humana.")
        lenses = article.get("analysis_lenses")
        if not isinstance(lenses, dict):
            errors.append(f"{label}: falta analysis_lenses.")
        else:
            for lens in ("realista", "liberal", "sintesis"):
                if not lenses.get(lens):
                    errors.append(f"{label}: falta la lente o síntesis {lens}.")

        sources = article.get("sources")
        if not isinstance(sources, list) or not sources:
            errors.append(f"{label}: debe registrar al menos una fuente enlazada.")
            continue
        for source_index, source in enumerate(sources):
            source_label = f"{label}, fuente #{source_index + 1}"
            for field in ("url", "medio", "tipo", "agenciaCompartida", "independiente"):
                if field not in source:
                    errors.append(f"{source_label}: falta {field}.")
            if schema_version == 2:
                for field in (
                    "pais_fuente", "region_fuente", "id_publicador",
                    "fecha_publicacion", "origen_informativo",
                ):
                    if field not in source:
                        errors.append(f"{source_label}: falta {field}.")
                country = source.get("pais_fuente")
                if country is not None and (
                    not isinstance(country, str)
                    or len(country) != 2
                    or not country.isalpha()
                    or country != country.upper()
                ):
                    errors.append(f"{source_label}: pais_fuente debe ser un código ISO 3166-1 alfa-2.")
                published_at = source.get("fecha_publicacion")
                if published_at is not None:
                    try:
                        datetime.fromisoformat(str(published_at).replace("Z", "+00:00"))
                    except (ValueError, TypeError):
                        errors.append(f"{source_label}: fecha_publicacion debe ser una fecha ISO 8601.")
            parsed = urlparse(str(source.get("url") or ""))
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                errors.append(f"{source_label}: URL inválida.")
            if source.get("tipo") not in SOURCE_TYPES:
                errors.append(f"{source_label}: tipo de fuente no reconocido.")
            if not isinstance(source.get("independiente"), bool):
                errors.append(f"{source_label}: independiente debe ser booleano.")
            if source.get("independiente") is True and source.get("independenciaVerificada") is not True:
                errors.append(f"{source_label}: independencia requiere revisión registrada.")
    return errors


def _request_url(url: str) -> str:
    parts = urlsplit(url)
    netloc = parts.netloc
    hostname = parts.hostname
    if hostname and not hostname.isascii():
        ascii_hostname = hostname.encode("idna").decode("ascii")
        userinfo = f"{netloc.rsplit('@', 1)[0]}@" if "@" in netloc else ""
        port = f":{parts.port}" if parts.port is not None else ""
        netloc = f"{userinfo}{ascii_hostname}{port}"
    path = quote(parts.path, safe="/%:@!$&'()*+,;=-._~")
    query = quote(parts.query, safe="/?%:@!$&'()*+,;=-._~")
    return urlunsplit((parts.scheme, netloc, path, query, ""))


def check_link(url: str, opener=None, attempts: int = 3) -> tuple[str, str]:
    opener = opener or urllib.request.urlopen
    try:
        request_url = _request_url(url)
    except (UnicodeError, ValueError) as exc:
        return "broken", f"URL inválida: {exc}"
    request = urllib.request.Request(
        request_url,
        headers={
            "User-Agent": "EjeGlobalEditorialCheck/1.0 (+https://geopolitycs.com/)",
            "Range": "bytes=0-0",
        },
        method="GET",
    )
    last_error = ""
    for attempt in range(attempts):
        try:
            with opener(request, timeout=10) as response:
                status = getattr(response, "status", None)
                if status is None:
                    status = response.getcode()
            if 200 <= status < 400:
                return "ok", str(status)
            if status in {404, 410}:
                return "broken", str(status)
            return "unverified", str(status)
        except urllib.error.HTTPError as exc:
            if exc.code in {404, 410}:
                return "broken", str(exc.code)
            if exc.code in {401, 403}:
                return "unverified", str(exc.code)
            last_error = f"HTTP {exc.code}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = str(exc)
        if attempt + 1 < attempts:
            time.sleep(attempt + 1)
    return "unverified", last_error or "sin respuesta verificable"


def inspect_links(
    articles: list[dict],
    opener=None,
    max_workers: int = 12,
) -> dict[str, list[dict]]:
    result = {"broken": [], "unverified": [], "checked": []}
    seen: set[str] = set()
    pending: list[tuple[str, str, str]] = []
    for article in articles:
        slug = article.get("slug", "")
        for source in _source_records(article):
            url = str(source.get("url") or "").strip()
            if not url or url in seen:
                continue
            seen.add(url)
            medio = source.get("medio") or source.get("name") or "Medio no identificado"
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                result["broken"].append({
                    "url": url,
                    "medio": medio,
                    "article": slug,
                    "detail": "URL inválida",
                })
                continue
            pending.append((url, medio, slug))

    if not pending:
        return result

    def _run_check(item: tuple[str, str, str]) -> tuple[str, dict]:
        url, medio, slug = item
        status, detail = check_link(url, opener=opener)
        return status, {
            "url": url,
            "medio": medio,
            "article": slug,
            "detail": detail,
        }

    worker_count = min(max(1, max_workers), len(pending))
    if worker_count == 1:
        checked_items = [_run_check(item) for item in pending]
    else:
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            checked_items = list(executor.map(_run_check, pending))

    for status, record in checked_items:
        if status == "broken":
            result["broken"].append(record)
        elif status == "unverified":
            result["unverified"].append(record)
        else:
            result["checked"].append(record)
    return result


def _append_link_report(path: Path, links: dict[str, list[dict]]) -> None:
    if path.exists():
        content = path.read_text(encoding="utf-8")
    else:
        content = f"# Revisión editorial diaria — {datetime.now(timezone.utc):%Y-%m-%d}\n"
    marker = "\n## Estado de enlaces\n"
    if marker in content:
        content = content.split(marker, 1)[0]
    broken = links["broken"]
    unverified = links["unverified"]
    checked = links["checked"]
    content += (
        f"{marker}\n"
        f"- Enlaces revisados: {len(checked) + len(broken) + len(unverified)}.\n"
        f"- Respondieron correctamente: {len(checked)}.\n"
        f"- No encontrados (404/410): {len(broken)}.\n"
        f"- No verificables por bloqueo o error transitorio: {len(unverified)}.\n\n"
    )
    if broken:
        content += "### Enlaces no encontrados\n\n"
        content += "".join(
            f"- `{item['url']}` — {item['medio']} ({item['detail']}; ficha `{item['article']}`).\n"
            for item in broken
        )
        content += "\n"
    if unverified:
        content += "### Enlaces no verificables\n\n"
        content += "".join(
            f"- `{item['url']}` — {item['medio']} ({item['detail']}; ficha `{item['article']}`).\n"
            for item in unverified
        )
        content += "\n"
    if not broken and not unverified:
        content += "No se detectaron enlaces con errores.\n"
    content += (
        "\nEl estado HTTP es una señal técnica, no una valoración de la credibilidad de una fuente. "
        "Los errores de acceso no detienen el build; la persona editora decide si debe reemplazarse un enlace.\n"
    )
    path.write_text(content, encoding="utf-8")


def audit_editorial_prose(articles: list[dict]) -> dict[str, list[dict]]:
    """Audita prosa periodística (Etapa 9) de los artículos publicados sin bloquear por defecto."""
    report: dict[str, list[dict]] = {
        "robotic_drafts": [],
        "style_warnings": [],
    }
    for index, article in enumerate(articles):
        slug = str(article.get("slug") or f"articulo-{index + 1}")
        body = article.get("body") if isinstance(article.get("body"), list) else []
        excerpt = str(article.get("excerpt") or "")
        summary = article.get("resumen_neutral")
        summary_str = summary if isinstance(summary, str) else ""
        title = str(article.get("title") or "")

        is_robotic = is_robotic_rss_article(
            schema_version=article.get("editorial_schema_version"),
            informative_summary=summary_str,
            excerpt=excerpt,
            body=body,
        )
        if is_robotic:
            report["robotic_drafts"].append({
                "slug": slug,
                "date": str(article.get("date") or ""),
                "reason": "borrador RSS pendiente de redacción periodística",
            })

        issues: list[str] = []
        joined = "\n".join(part for part in [title, excerpt, summary_str, *(str(p or "") for p in body)] if part)
        leaks = detect_internal_leaks(joined)
        if leaks and not is_robotic:
            issues.append(f"fugas internas: {', '.join(leaks)}")
        cliches = detect_llm_cliches(joined)
        if cliches:
            issues.append(f"clichés LLM: {', '.join(cliches)}")
        det = DETERMINISTIC_PREDICTION_RE.findall(_norm_basic(joined))
        if det:
            issues.append(f"lenguaje determinista: {', '.join(det)}")
        chips = detect_attachment_chips(joined)
        if chips:
            issues.append(f"chips de adjunto: {', '.join(chips)}")
        if TRUNCATED_ELLIPSIS_RE.search(excerpt.strip()) or TRUNCATED_ELLIPSIS_RE.search(summary_str.strip()):
            issues.append("resumen/excerpt truncado con elipsis")
        for p_idx, paragraph in enumerate(body, 1):
            if TRUNCATED_ELLIPSIS_RE.search(str(paragraph or "").strip()):
                issues.append(f"párrafo #{p_idx} truncado con elipsis")
                break

        if issues:
            report["style_warnings"].append({
                "slug": slug,
                "issues": issues,
            })

    return report


def _append_prose_report(path: Path, prose_audit: dict[str, list[dict]]) -> None:
    if path.exists():
        content = path.read_text(encoding="utf-8")
    else:
        content = f"# Revisión editorial diaria — {datetime.now(timezone.utc):%Y-%m-%d}\n"
    marker = "\n## Control de estilo periodístico (Etapa 9)\n"
    if marker in content:
        content = content.split(marker, 1)[0]
    robotic = prose_audit["robotic_drafts"]
    warnings = prose_audit["style_warnings"]
    content += (
        f"{marker}\n"
        f"- Artículos pendientes de redacción periodística (borrador RSS): {len(robotic)}.\n"
        f"- Alertas de estilo periodístico (clichés, fugas, chips o truncados): {len(warnings)}.\n\n"
    )
    if robotic:
        content += "### Borradores RSS pendientes de transformación periodística\n\n"
        content += "".join(
            f"- `{item['slug']}` ({item['date'] or 'sin fecha'}): {item['reason']}.\n"
            for item in robotic[:30]
        )
        if len(robotic) > 30:
            content += f"- *(... y {len(robotic) - 30} artículos adicionales; ver `borradores/lotes_gemini/INDICE.md`.)*\n"
        content += "\n"
    if warnings:
        content += "### Alertas de estilo detectadas\n\n"
        content += "".join(
            f"- `{item['slug']}`: {'; '.join(item['issues'])}.\n"
            for item in warnings[:30]
        )
        content += "\n"
    if not robotic and not warnings:
        content += "No se detectaron borradores robóticos ni alertas de estilo periodístico.\n"
    content += (
        "\nEstas comprobaciones emiten advertencias informativas en el PR y no bloquean la fusión a `main`. "
        "Para transformar borradores pendientes sin API, usa `prompts/transformacion_periodistica_v1.md` "
        "con los lotes de `borradores/lotes_gemini/` y aplícalos con `scripts/apply_gemini_markdown.py`.\n"
    )
    path.write_text(content, encoding="utf-8")


def _write_github_summary(
    articles: list[dict],
    links: dict[str, list[dict]],
    prose_audit: dict[str, list[dict]] | None = None,
) -> str:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    new_articles = [
        article for article in articles
        if article.get("date") == today and article.get("editorial_schema_version") in {1, 2}
    ]
    report_path = ROOT / "borradores" / f"{today}-revision.md"
    report = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
    summary = (
        "Resumen de controles editoriales:\n"
        f"- Noticias nuevas propuestas: {len(new_articles)}.\n"
        f"- Fichas existentes conservadas: {len(articles) - len(new_articles)}.\n"
        f"- Enlaces rotos (404/410): {len(links['broken'])}.\n"
        f"- Enlaces no verificables: {len(links['unverified'])}.\n"
        f"- Informe: `borradores/{today}-revision.md`.\n"
    )
    if prose_audit is not None:
        robotic_count = len(prose_audit["robotic_drafts"])
        style_count = len(prose_audit["style_warnings"])
        summary += (
            f"- Pendientes de redacción periodística (borrador RSS): {robotic_count}.\n"
            f"- Alertas de estilo periodístico (Etapa 9): {style_count}.\n"
        )
    if report:
        for line in report.splitlines():
            if line.startswith((
                "- Artículos RSS válidos ingeridos:",
                "- Candidatos pendientes por falta de corroboración:",
                "- Feeds con error:",
                "- Grupos de reportes",
                "- Candidatos sin vínculo",
                "- Candidatos sin región",
                "- Duplicados detectados",
                "- Correcciones objetivas",
            )):
                summary += f"{line}\n"
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as output:
            output.write("summary<<EJE_GLOBAL_SUMMARY\n")
            output.write(summary)
            output.write("EJE_GLOBAL_SUMMARY\n")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-links", action="store_true", help="Comprueba los enlaces y los registra en el PR diario")
    parser.add_argument(
        "--strict-prose",
        action="store_true",
        help="Falla con código 1 si existen borradores RSS sin redactar o alertas de estilo Etapa 9",
    )
    args = parser.parse_args()

    articles = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    errors = validate_articles(articles)
    if not GUIDE_FILE.is_file():
        errors.append("Falta guia-editorial.html.")
    if not SITEMAP_FILE.is_file() or "guia-editorial.html" not in SITEMAP_FILE.read_text(encoding="utf-8"):
        errors.append("sitemap.xml debe incluir guia-editorial.html.")
    robots_file = ROOT / "robots.txt"
    if not robots_file.is_file() or "https://geopolitycs.com/sitemap.xml" not in robots_file.read_text(encoding="utf-8"):
        errors.append("robots.txt debe incluir la URL absoluta https://geopolitycs.com/sitemap.xml.")
    if errors:
        for error in errors:
            print(f"[ERROR] {error}")
        return 1

    prose_audit = audit_editorial_prose(articles)
    in_gha = os.environ.get("GITHUB_ACTIONS", "").lower() == "true"
    if prose_audit["robotic_drafts"]:
        msg = (
            f"Hay {len(prose_audit['robotic_drafts'])} artículos en borrador RSS pendientes de redacción "
            "periodística (ver borradores/lotes_gemini/ y prompts/transformacion_periodistica_v1.md)."
        )
        print(f"::warning::{msg}" if in_gha else f"[WARN] {msg}")
    for warn in prose_audit["style_warnings"]:
        msg = f"Estilo periodístico ({warn['slug']}): {'; '.join(warn['issues'])}."
        print(f"::warning::{msg}" if in_gha else f"[WARN] {msg}")

    links = {"broken": [], "unverified": [], "checked": []}
    if args.check_links:
        links = inspect_links(articles)
        report_file = ROOT / "borradores" / f"{datetime.now(timezone.utc):%Y-%m-%d}-revision.md"
        _append_link_report(report_file, links)
        _append_prose_report(report_file, prose_audit)

    summary = _write_github_summary(articles, links, prose_audit=prose_audit)
    print(summary, end="")
    if args.strict_prose and (prose_audit["robotic_drafts"] or prose_audit["style_warnings"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
