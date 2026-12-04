#!/usr/bin/env python3
"""Validate article metadata and report source-link availability."""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlparse, urlsplit, urlunsplit
from uuid import UUID

ROOT = Path(__file__).resolve().parent.parent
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


def inspect_links(articles: list[dict], opener=None) -> dict[str, list[dict]]:
    result = {"broken": [], "unverified": [], "checked": []}
    seen = set()
    for article in articles:
        for source in _source_records(article):
            url = str(source.get("url") or "").strip()
            if not url or url in seen:
                continue
            seen.add(url)
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                result["broken"].append({
                    "url": url,
                    "medio": source.get("medio") or source.get("name") or "Medio no identificado",
                    "article": article.get("slug", ""),
                    "detail": "URL inválida",
                })
                continue
            status, detail = check_link(url, opener=opener)
            record = {
                "url": url,
                "medio": source.get("medio") or source.get("name") or "Medio no identificado",
                "article": article.get("slug", ""),
                "detail": detail,
            }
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


def _write_github_summary(articles: list[dict], links: dict[str, list[dict]]) -> str:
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
    if report:
        for line in report.splitlines():
            if line.startswith((
                "- Artículos RSS válidos ingeridos:",
                "- Noticias nuevas propuestas:",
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

    links = {"broken": [], "unverified": [], "checked": []}
    if args.check_links:
        links = inspect_links(articles)
        _append_link_report(
            ROOT / "borradores" / f"{datetime.now(timezone.utc):%Y-%m-%d}-revision.md",
            links,
        )
    summary = _write_github_summary(articles, links)
    print(summary, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
