#!/usr/bin/env python3
"""Sincroniza dossiers escritos en Markdown / exportados desde Google Docs hacia archive/ y el sitio estático."""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import NAMESPACE_URL, uuid5

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global import ARCHIVE_DIR, CONFIG_DIR
from eje_global.ai.validator_stage9 import (
    DETERMINISTIC_PREDICTION_RE,
    TRUNCATED_ELLIPSIS_RE,
    _norm_basic,
    detect_attachment_chips,
    detect_internal_leaks,
    detect_pipeline_jargon,
)
from eje_global.archive.store import ArchiveStore
from eje_global.archive.writer import rebuild_articles_projection
from eje_global.build.renderer import SiteRenderer
from eje_global.schemas.models import CorrectionLog, Dossier, EventRecord, SourceDocument

DOSSIERS_CONTENT_DIR = ROOT / "contenido" / "dossiers"

HEADER_KEY_MAP = {
    "titulo": "title",
    "title": "title",
    "subtitulo": "subtitle",
    "subtitle": "subtitle",
    "resumen": "subtitle",
    "bajada": "subtitle",
    "region": "region",
    "estado": "status",
    "status": "status",
    "fecha": "date",
    "date": "date",
    "tiempo de lectura": "read_time",
    "read_time": "read_time",
    "lectura": "read_time",
    "autor": "author",
    "author": "author",
    "slug": "slug",
    "fuentes": "sources",
    "sources": "sources",
}

VALID_STATES = {
    "borrador": "borrador",
    "draft": "borrador",
    "publicado": "publicado",
    "published": "publicado",
    "activo": "publicado",
    "archivado": "archivado",
    "archived": "archivado",
}

MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
URL_RE = re.compile(r"(https?://[^\s<>)\]]+)")
ESCAPED_MD_PUNCT_RE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|:])")
HORIZONTAL_RULE_RE = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})$")


@dataclass
class DossierSourceInput:
    name: str
    url: str


@dataclass
class ParsedDossier:
    source_path: Path
    slug: str
    title: str
    subtitle: str
    region: str
    region_label: str
    status: str
    date: str
    read_time: str
    author: str
    sources: list[DossierSourceInput] = field(default_factory=list)
    body: list[str] = field(default_factory=list)


def _clean_gdocs_text(text: str) -> str:
    """Limpia escapes comunes de Google Docs al exportar a Markdown."""
    cleaned = ESCAPED_MD_PUNCT_RE.sub(r"\1", text.strip())
    # Quitar negritas/cursivas envolventes de etiquetas o encabezados simples
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    return cleaned.strip()


def _strip_wrapping_emphasis(text: str) -> str:
    value = text.strip()
    while (
        (value.startswith("**") and value.endswith("**") and len(value) > 4)
        or (value.startswith("__") and value.endswith("__") and len(value) > 4)
        or (value.startswith("*") and value.endswith("*") and len(value) > 2)
    ):
        if value.startswith(("**", "__")):
            value = value[2:-2].strip()
        else:
            value = value[1:-1].strip()
    return value


def _slugify(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    return slug[:90].strip("-")


def _load_region_lookup() -> tuple[dict[str, str], dict[str, str]]:
    taxonomy = json.loads((CONFIG_DIR / "taxonomy.json").read_text(encoding="utf-8"))
    regions_cfg: dict[str, dict[str, str]] = taxonomy["regions"]
    alias_to_key: dict[str, str] = {}
    key_to_label: dict[str, str] = {}
    for key, meta in regions_cfg.items():
        label = str(meta.get("label") or key)
        key_to_label[key] = label
        alias_to_key[_norm_basic(key)] = key
        alias_to_key[_norm_basic(label)] = key
        alias_to_key[_norm_basic(key.replace("-", " "))] = key
    return alias_to_key, key_to_label


def _parse_source_line(raw_line: str) -> DossierSourceInput | None:
    line = raw_line.strip()
    line = re.sub(r"^[-*•]\s+", "", line).strip()
    if not line:
        return None
    line = _clean_gdocs_text(line)

    # Formato: Nombre | https://... (también soporta Google Docs [https://...](https://...))
    if "|" in line:
        left, right = line.split("|", 1)
        name = _strip_wrapping_emphasis(left.strip())
        right = right.strip()
        md_match = MD_LINK_RE.search(right)
        if md_match:
            url = md_match.group(2).strip()
        else:
            url_match = URL_RE.search(right)
            url = url_match.group(1).strip() if url_match else right
        return DossierSourceInput(name=name or url, url=url)

    # Formato Markdown: [Nombre](https://...)
    md_match = MD_LINK_RE.search(line)
    if md_match:
        name = _strip_wrapping_emphasis(md_match.group(1).strip())
        url = md_match.group(2).strip()
        return DossierSourceInput(name=name or url, url=url)

    # Formato URL suelta o "Nombre: https://..."
    url_match = URL_RE.search(line)
    if url_match:
        url = url_match.group(1).strip().rstrip(".,;:")
        prefix = line[: url_match.start()].strip().rstrip(":-–—").strip()
        name = _strip_wrapping_emphasis(prefix) or (urlparse(url).hostname or url)
        return DossierSourceInput(name=name, url=url)

    return DossierSourceInput(name=_strip_wrapping_emphasis(line), url="")


def _parse_header_and_body(raw_text: str) -> tuple[dict[str, Any], list[str]]:
    text = raw_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")

    meta: dict[str, Any] = {"sources": []}
    idx = 0
    in_yaml_frontmatter = False

    # Saltar líneas vacías iniciales
    while idx < len(lines) and not lines[idx].strip():
        idx += 1

    if idx < len(lines) and lines[idx].strip() == "---":
        in_yaml_frontmatter = True
        idx += 1

    current_list_key: str | None = None
    body_start_idx = idx

    def _match_header_key(line_text: str) -> tuple[str | None, str]:
        unwrapped = _clean_gdocs_text(line_text)
        m = re.match(
            r"^(?:\*\*|__|\*)?([A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9 _-]+?)(?:\*\*|__|\*)?\s*:\s*(?:\*\*|__|\*)?\s*(.*)$",
            unwrapped,
        )
        if not m:
            return None, ""
        raw_k = _norm_basic(m.group(1).strip())
        canonical_k = HEADER_KEY_MAP.get(raw_k)
        if canonical_k is None:
            return None, ""
        return canonical_k, _strip_wrapping_emphasis(m.group(2).strip())

    while idx < len(lines):
        raw_line = lines[idx]
        stripped = raw_line.strip()

        if HORIZONTAL_RULE_RE.match(stripped):
            idx += 1
            body_start_idx = idx
            break

        if not stripped:
            if in_yaml_frontmatter:
                idx += 1
                continue
            # Google Docs al exportar a Markdown suele insertar una línea en blanco
            # entre **Fuentes:** y las viñetas, o entre metadatos contiguos.
            peek = idx + 1
            while peek < len(lines) and not lines[peek].strip():
                peek += 1
            if peek < len(lines):
                next_s = lines[peek].strip()
                if current_list_key == "sources" and re.match(r"^(?:[-*•]\s+|\d+\.\s+)", next_s):
                    idx += 1
                    continue
                next_key, _ = _match_header_key(next_s)
                if next_key is not None:
                    idx += 1
                    continue
            # En cabecera libre (Google Docs), la primera línea en blanco tras metadatos inicia el cuerpo
            if len(meta) > 1 or meta["sources"]:
                idx += 1
                body_start_idx = idx
                break
            idx += 1
            continue

        # Permitir viñetas bajo "Fuentes:"
        if current_list_key == "sources" and re.match(r"^(?:[-*•]\s+|\d+\.\s+)", stripped):
            src = _parse_source_line(stripped)
            if src is not None:
                meta["sources"].append(src)
            idx += 1
            body_start_idx = idx
            continue

        # Detectar "Clave: Valor" (incluyendo **Clave:** Valor de Google Docs)
        canonical_key, value = _match_header_key(stripped)
        if canonical_key is not None:
            if canonical_key == "sources":
                current_list_key = "sources"
                if value:
                    src = _parse_source_line(value)
                    if src is not None:
                        meta["sources"].append(src)
            else:
                current_list_key = None
                meta[canonical_key] = value
            idx += 1
            body_start_idx = idx
            continue

        # Si ya estábamos leyendo cabecera libre y aparece un encabezado # o texto narrativo, empieza el cuerpo
        if not in_yaml_frontmatter:
            body_start_idx = idx
            break

        idx += 1
        body_start_idx = idx

    body_lines = lines[body_start_idx:]
    paragraphs: list[str] = []
    buf: list[str] = []

    def _flush() -> None:
        if not buf:
            return
        joined = " ".join(buf).strip()
        if joined:
            paragraphs.append(joined)
        buf.clear()

    for line in body_lines:
        s = line.strip()
        if not s or HORIZONTAL_RULE_RE.match(s):
            _flush()
            continue
        # Subtítulos Markdown (## o ###) o Título 1 (#) en el cuerpo
        heading_match = re.match(r"^(#{1,3})\s+(.+)$", s)
        if heading_match:
            _flush()
            level = len(heading_match.group(1))
            heading_text = _strip_wrapping_emphasis(_clean_gdocs_text(heading_match.group(2)))
            if heading_text:
                prefix = "### " if level >= 3 else "## "
                paragraphs.append(f"{prefix}{heading_text}")
            continue
        cleaned = _clean_gdocs_text(s)
        # Quitar viñetas sueltas convirtiéndolas en párrafo independiente
        if re.match(r"^[-*•]\s+", cleaned):
            _flush()
            paragraphs.append(re.sub(r"^[-*•]\s+", "", cleaned).strip())
            continue
        buf.append(cleaned)
    _flush()

    return meta, paragraphs


def parse_dossier_text(
    raw_text: str,
    *,
    source_path: Path,
    status_override: str | None = None,
) -> tuple[ParsedDossier | None, list[str]]:
    """Parsea y valida el texto Markdown de un dossier (compatible con exportación de Google Docs)."""
    errors: list[str] = []
    meta, body = _parse_header_and_body(raw_text)

    status_input = status_override if status_override is not None else str(meta.get("status") or "borrador")
    status_raw = _norm_basic(status_input)
    status = VALID_STATES.get(status_raw)
    if status is None:
        errors.append(
            f"{source_path.name}: estado no reconocido ({meta.get('status')!r}); usa borrador, publicado o archivado."
        )
        return None, errors

    title = str(meta.get("title") or "").strip()
    subtitle = str(meta.get("subtitle") or "").strip()
    if not title:
        errors.append(f"{source_path.name}: falta el campo obligatorio 'Título'.")
    if not subtitle:
        errors.append(f"{source_path.name}: falta el campo obligatorio 'Subtítulo'.")

    alias_to_key, key_to_label = _load_region_lookup()
    region_raw = _norm_basic(str(meta.get("region") or ""))
    region = alias_to_key.get(region_raw, "")
    if not region:
        errors.append(
            f"{source_path.name}: región no reconocida ({meta.get('region')!r}); válidas: {', '.join(sorted(key_to_label))}."
        )
    region_label = key_to_label.get(region, region)

    date_str = str(meta.get("date") or datetime.now(timezone.utc).strftime("%Y-%m-%d")).strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
        errors.append(f"{source_path.name}: fecha inválida ({date_str!r}); usa formato YYYY-MM-DD.")

    slug_raw = str(meta.get("slug") or source_path.stem).strip()
    slug = _slugify(slug_raw or title)
    if not slug:
        errors.append(f"{source_path.name}: no se pudo generar un slug válido.")

    sources: list[DossierSourceInput] = list(meta.get("sources") or [])
    for idx, src in enumerate(sources, 1):
        if src.url:
            parsed = urlparse(src.url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                errors.append(f"{source_path.name}: fuente #{idx} tiene URL inválida ({src.url!r}).")

    if status == "publicado":
        narrative_paragraphs = [p for p in body if not p.startswith(("## ", "### "))]
        if len(narrative_paragraphs) < 2:
            errors.append(f"{source_path.name}: un dossier publicado debe tener al menos 2 párrafos narrativos.")

        # Control de higiene editorial Etapa 9
        joined = "\n".join([title, subtitle, *body])
        leaks = detect_internal_leaks(joined) + detect_pipeline_jargon(joined)
        if leaks:
            errors.append(f"{source_path.name}: fugas internas o jerga de pipeline detectadas: {leaks}")
        chips = detect_attachment_chips(joined)
        if chips:
            errors.append(f"{source_path.name}: marcadores de adjunto detectados: {chips}")
        det = DETERMINISTIC_PREDICTION_RE.findall(_norm_basic(joined))
        if det:
            errors.append(f"{source_path.name}: lenguaje predictivo determinista detectado: {det}")
        if TRUNCATED_ELLIPSIS_RE.search(title) or TRUNCATED_ELLIPSIS_RE.search(subtitle):
            errors.append(f"{source_path.name}: título o subtítulo termina en elipsis truncada.")

    word_count = sum(len(p.split()) for p in body)
    default_read_time = f"{max(3, round(word_count / 200))} min" if word_count else "5 min"
    read_time = str(meta.get("read_time") or default_read_time).strip()
    author = str(meta.get("author") or "EJE GLOBAL Dossier").strip()

    if errors:
        return None, errors

    return (
        ParsedDossier(
            source_path=source_path,
            slug=slug,
            title=title,
            subtitle=subtitle,
            region=region,
            region_label=region_label,
            status=status,
            date=date_str,
            read_time=read_time,
            author=author,
            sources=sources,
            body=body,
        ),
        [],
    )


def parse_dossier_file(path: Path) -> tuple[ParsedDossier | None, list[str]]:
    """Parsea y valida un archivo Markdown de dossier (compatible con exportación de Google Docs)."""
    return parse_dossier_text(path.read_text(encoding="utf-8"), source_path=path)


def sync_dossiers(
    *,
    dossiers_dir: Path = DOSSIERS_CONTENT_DIR,
    archive_dir: Path = ARCHIVE_DIR,
    root: Path = ROOT,
    articles_json: Path | None = None,
    author_handle: str = "@editorial-dossier",
    render: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Sincroniza todos los archivos Markdown de dossiers hacia archive/, data/articles.json y HTML."""
    report: dict[str, Any] = {
        "scanned": 0,
        "published": [],
        "updated": [],
        "archived": [],
        "drafts_skipped": [],
        "errors": [],
    }

    if not dossiers_dir.is_dir():
        return report

    md_files = sorted(
        p
        for p in dossiers_dir.glob("*.md")
        if not p.name.startswith("_") and p.name.lower() != "readme.md"
    )
    report["scanned"] = len(md_files)
    if not md_files:
        return report

    store = ArchiveStore(archive_dir)
    if not dry_run:
        store.ensure_dirs()

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    refresh_slugs: set[str] = set()
    changed = False

    for path in md_files:
        parsed, errs = parse_dossier_file(path)
        if errs or parsed is None:
            report["errors"].extend(errs)
            continue

        if parsed.status == "borrador":
            report["drafts_skipped"].append(parsed.slug)
            continue

        existing = store.load_event_by_slug(parsed.slug)

        if parsed.status == "archivado":
            if existing is None or existing.editorial_status == "archived":
                report["archived"].append(parsed.slug)
                continue
            if not dry_run:
                corrections = list(existing.corrections)
                corrections.append(
                    CorrectionLog(
                        correction_id=f"cor_dos_arch_{existing.event_id[:12]}_{len(corrections) + 1}",
                        event_id=existing.event_id,
                        date_utc=now_iso,
                        correction_type="editorial",
                        field_changed="editorial_status",
                        before_summary=existing.editorial_status,
                        after_summary="archived",
                        reason=f"Dossier marcado como archivado desde {path.name}.",
                        author=author_handle,
                    )
                )
                updated_ev = existing.model_copy(
                    update={
                        "editorial_status": "archived",
                        "updated_at": now_iso,
                        "corrections": corrections,
                    }
                )
                store.save_event(updated_ev)
                dossier_path = store.dossiers_dir / f"{parsed.slug}.json"
                if dossier_path.is_file():
                    dossier_obj = Dossier.model_validate_json(dossier_path.read_text(encoding="utf-8"))
                    store.save_dossier(dossier_obj.model_copy(update={"status": "archivado", "updated_at": now_iso}))
                changed = True
            report["archived"].append(parsed.slug)
            continue

        # Estado == "publicado"
        if existing is not None and existing.editorial_status == "archived":
            report["errors"].append(
                f"{path.name}: el slug {parsed.slug!r} ya fue archivado inmutablemente; usa un slug nuevo para republicar."
            )
            continue

        source_docs = [
            SourceDocument(
                source_id=f"src_dos_{uuid5(NAMESPACE_URL, f'{parsed.slug}:{i}:{src.url or src.name}').hex[:12]}",
                url=src.url,
                publisher_name=src.name,
                source_tier="primaria_documento" if src.url else "otro",
                legacy_tipo="medio-primario" if src.url else "otro",
                language="es",
                independent=False,
                independence_verified=False,
            )
            for i, src in enumerate(parsed.sources, 1)
            if src.url
        ]
        corroboration = "independencia_no_verificada" if len(source_docs) >= 2 else (
            "fuente_unica" if len(source_docs) == 1 else "limitada_legado"
        )

        event_id = existing.event_id if existing is not None else str(
            uuid5(NAMESPACE_URL, f"https://geopolitycs.com/dossiers/{parsed.slug}")
        )
        captured_at = existing.captured_at if existing is not None else f"{parsed.date}T00:00:00Z"
        corrections = list(existing.corrections) if existing is not None else []

        if existing is not None:
            has_content_change = (
                existing.headline != parsed.title
                or existing.event_summary != parsed.subtitle
                or existing.primary_region != parsed.region
                or existing.body != parsed.body
                or existing.read_time != parsed.read_time
                or [s.url for s in existing.sources] != [s.url for s in source_docs]
            )
            if not has_content_change:
                continue
            corrections.append(
                CorrectionLog(
                    correction_id=f"cor_dos_upd_{event_id[:12]}_{len(corrections) + 1}",
                    event_id=event_id,
                    date_utc=now_iso,
                    correction_type="editorial",
                    field_changed="dossier_content",
                    before_summary=f"{existing.headline[:80]} ({len(existing.body)} bloques)",
                    after_summary=f"{parsed.title[:80]} ({len(parsed.body)} bloques)",
                    reason=f"Actualización de dossier desde {path.name}.",
                    author=author_handle,
                )
            )

        record = EventRecord(
            event_id=event_id,
            slug=parsed.slug,
            schema_version=0,
            editorial_status="published",
            headline=parsed.title,
            event_summary=parsed.subtitle,
            informative_summary=parsed.subtitle,
            original_language="es",
            route_to_global=False,
            event_date=parsed.date,
            captured_at=captured_at,
            published_at=f"{parsed.date}T00:00:00Z",
            updated_at=now_iso,
            read_time=parsed.read_time,
            primary_region=parsed.region,
            region_label=parsed.region_label,
            regions=[parsed.region],
            source_name=parsed.author,
            corroboration_level=corroboration,
            sources=source_docs,
            corrections=corrections,
            is_dossier=True,
            body=parsed.body,
            editorial_review_required=False,
        )

        dossier = Dossier(
            dossier_id=f"dos_{parsed.slug}",
            slug=parsed.slug,
            title=parsed.title,
            subtitle=parsed.subtitle,
            region=parsed.region,
            framework_summary=parsed.subtitle,
            status="activo",
            event_ids=[event_id],
            updated_at=now_iso,
        )

        if not dry_run:
            store.save_event(record)
            store.save_dossier(dossier)
            changed = True
            refresh_slugs.add(parsed.slug)

        if existing is not None:
            report["updated"].append(parsed.slug)
        else:
            report["published"].append(parsed.slug)

    if not dry_run and changed:
        out_articles = articles_json or (root / "data" / "articles.json")
        rebuild_articles_projection(store=store, archive_dir=archive_dir, output_path=out_articles)
        if render:
            renderer = SiteRenderer(root=root, archive_dir=archive_dir)
            report["build_stats"] = renderer.render_all(refresh_slugs=refresh_slugs)

    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Sincroniza dossiers de contenido/dossiers/*.md (Google Docs / Markdown) hacia archive/ y el sitio."
    )
    parser.add_argument("--dossiers-dir", type=Path, default=DOSSIERS_CONTENT_DIR)
    parser.add_argument("--dry-run", action="store_true", help="Valida los dossiers sin escribir archivos.")
    parser.add_argument("--no-render", action="store_true", help="No regenera HTMLs tras actualizar archive/.")
    args = parser.parse_args()

    report = sync_dossiers(
        dossiers_dir=args.dossiers_dir,
        dry_run=args.dry_run,
        render=not args.no_render,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
