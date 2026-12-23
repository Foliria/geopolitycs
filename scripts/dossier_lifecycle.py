#!/usr/bin/env python3
"""Automatización del ciclo de vida de dossiers entre Google Drive (Borradores / Publicados / Archivados) y EJE GLOBAL."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global import ARCHIVE_DIR, CONFIG_DIR
from eje_global.ai.validator_stage9 import _norm_basic
from eje_global.archive.store import ArchiveStore
from scripts.sync_dossiers import (
    DOSSIERS_CONTENT_DIR,
    HORIZONTAL_RULE_RE,
    VALID_STATES,
    _clean_gdocs_text,
    _load_region_lookup,
    _parse_header_and_body,
    _slugify,
    parse_dossier_text,
    sync_dossiers,
)

DRIVE_CONFIG_PATH = CONFIG_DIR / "drive_dossiers.json"
MANIFEST_FILENAME = "drive_manifest.json"
GDOC_MIME = "application/vnd.google-apps.document"
PHASES_ORDER = ("borrador", "publicado", "archivado")

STATUS_LINE_RE = re.compile(
    r"^(\s*(?:\*\*|__|\*)?(?:Estado|Status)(?:\*\*|__|\*)?\s*:\s*(?:\*\*|__|\*)?[ \t]*)(.+?)((?:\*\*|__|\*)?[ \t]*)$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class DriveFileEntry:
    file_id: str
    name: str
    mime_type: str
    modified_time: str = ""
    phase: str = ""


class DriveGateway(Protocol):
    """Interfaz desacoplada para operar sobre Google Drive y Google Docs (CLI real o doble en pruebas)."""

    def list_folder_docs(self, folder_id: str) -> list[DriveFileEntry]: ...

    def export_markdown(self, file_id: str, dest_path: Path) -> None: ...

    def move_file(self, file_id: str, target_folder_id: str) -> None: ...

    def copy_file(self, file_id: str, new_name: str, parent_folder_id: str) -> str: ...

    def update_doc_status(self, file_id: str, new_status: str) -> None: ...

    def replace_doc_fields(self, file_id: str, replacements: list[tuple[str, str]]) -> None: ...


class CliDriveGateway:
    """Implementación real que delega en los CLIs conectados `gdrive` y `gdocs`."""

    def __init__(self, gdrive_bin: str = "gdrive", gdocs_bin: str = "gdocs") -> None:
        self.gdrive_bin = gdrive_bin
        self.gdocs_bin = gdocs_bin

    @staticmethod
    def _run(cmd: list[str]) -> str:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(f"Error ejecutando {' '.join(cmd)}: {err}")
        return proc.stdout

    def list_folder_docs(self, folder_id: str) -> list[DriveFileEntry]:
        raw = self._run([self.gdrive_bin, "readonly", "ls", folder_id, "--json"])
        text = raw.strip()
        if not text:
            return []
        items = json.loads(text)
        entries: list[DriveFileEntry] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            mime = str(item.get("mimeType") or "")
            name = str(item.get("name") or "").strip()
            file_id = str(item.get("id") or "").strip()
            if not file_id or not name:
                continue
            if mime != GDOC_MIME:
                continue
            if name.startswith("_") or name.lower() in {"readme", "readme.md"}:
                continue
            entries.append(
                DriveFileEntry(
                    file_id=file_id,
                    name=name,
                    mime_type=mime,
                    modified_time=str(item.get("modifiedTime") or ""),
                )
            )
        return entries

    def export_markdown(self, file_id: str, dest_path: Path) -> None:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        self._run([self.gdrive_bin, "readonly", "export", file_id, str(dest_path), "--format", "md"])

    def move_file(self, file_id: str, target_folder_id: str) -> None:
        self._run([self.gdrive_bin, "mutate", "mv", file_id, target_folder_id])

    def copy_file(self, file_id: str, new_name: str, parent_folder_id: str) -> str:
        out = self._run(
            [self.gdrive_bin, "mutate", "cp", file_id, new_name, "--parent", parent_folder_id, "--json"]
        ).strip()
        if out.startswith("{"):
            data = json.loads(out)
            copied_id = str(data.get("id") or data.get("fileId") or "").strip()
            if copied_id:
                return copied_id
        match = re.search(r"\(ID:\s*([A-Za-z0-9_-]+)\)", out)
        if match:
            return match.group(1)
        raise RuntimeError(f"No se pudo determinar el ID del documento copiado: {out}")

    def update_doc_status(self, file_id: str, new_status: str) -> None:
        expr = f"s/(Estado|Status):\\s*\\S+/Estado: {new_status}/"
        self._run([self.gdocs_bin, "mutate", "sed", file_id, expr, "--regex", "--first", "-i"])

    def replace_doc_fields(self, file_id: str, replacements: list[tuple[str, str]]) -> None:
        if not replacements:
            return
        cmd = [self.gdocs_bin, "mutate", "sed", file_id, "--first"]
        for old_text, new_text in replacements:
            safe_old = old_text.replace("\\", "\\\\").replace("/", "\\/")
            safe_new = new_text.replace("\\", "\\\\").replace("/", "\\/")
            cmd.extend(["-e", f"s/{safe_old}/{safe_new}/"])
        self._run(cmd)


def load_drive_config(config_path: Path = DRIVE_CONFIG_PATH) -> dict[str, Any]:
    if not config_path.is_file():
        raise FileNotFoundError(
            f"No existe la configuración de carpetas de Drive en {config_path}. "
            "Crea config/drive_dossiers.json con los IDs de Borradores, Publicados y Archivados."
        )
    return json.loads(config_path.read_text(encoding="utf-8"))


def load_manifest(dossiers_dir: Path) -> dict[str, Any]:
    manifest_path = dossiers_dir / MANIFEST_FILENAME
    if not manifest_path.is_file():
        return {"version": 1, "dossiers": {}}
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("dossiers"), dict):
        return {"version": 1, "dossiers": {}}
    return data


def save_manifest(dossiers_dir: Path, manifest: dict[str, Any]) -> None:
    dossiers_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = dossiers_dir / MANIFEST_FILENAME
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def doc_edit_url(doc_id: str) -> str:
    return f"https://docs.google.com/document/d/{doc_id}/edit"


def folder_url(folder_id: str) -> str:
    return f"https://drive.google.com/drive/folders/{folder_id}"


def normalize_phase(raw_phase: str) -> str:
    norm = _norm_basic(raw_phase)
    phase = VALID_STATES.get(norm)
    if phase is None:
        raise ValueError(f"Fase no válida ({raw_phase!r}); usa borrador, publicado o archivado.")
    return phase


def update_markdown_status(raw_text: str, new_status: str) -> str:
    """Actualiza el campo Estado/Status únicamente en la cabecera del archivo Markdown."""
    phase = normalize_phase(new_status)
    bom = "\ufeff" if raw_text.startswith("\ufeff") else ""
    body_text = raw_text[1:] if bom else raw_text
    lines = body_text.splitlines()
    ends_with_newline = body_text.endswith("\n")

    in_yaml = False
    first_non_empty = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if first_non_empty is not None and lines[first_non_empty].strip() == "---":
        in_yaml = True

    header_end = len(lines)
    idx = (first_non_empty + 1) if (in_yaml and first_non_empty is not None) else (first_non_empty or 0)
    seen_header_lines = False
    while idx < len(lines):
        s = lines[idx].strip()
        if HORIZONTAL_RULE_RE.match(s):
            header_end = idx
            break
        if not s:
            if in_yaml:
                idx += 1
                continue
            peek = idx + 1
            while peek < len(lines) and not lines[peek].strip():
                peek += 1
            if peek < len(lines):
                next_clean = _clean_gdocs_text(lines[peek].strip())
                if re.match(r"^(?:[-*•]\s+|\d+\.\s+)", lines[peek].strip()):
                    idx += 1
                    continue
                if re.match(
                    r"^(?:\*\*|__|\*)?(?:Título|Titulo|Title|Subtítulo|Subtitulo|Subtitle|Resumen|Bajada|Región|Region|Estado|Status|Fecha|Date|Tiempo de lectura|Read_time|Lectura|Autor|Author|Slug|Fuentes|Sources)(?:\*\*|__|\*)?\s*:",
                    next_clean,
                    re.IGNORECASE,
                ):
                    idx += 1
                    continue
            if seen_header_lines:
                header_end = idx
                break
            idx += 1
            continue
        seen_header_lines = True
        idx += 1

    replaced = False
    for i in range(header_end):
        m = STATUS_LINE_RE.match(lines[i])
        if m:
            lines[i] = f"{m.group(1)}{phase}{m.group(3)}"
            replaced = True
            break

    if not replaced:
        insert_at = (first_non_empty + 1) if (in_yaml and first_non_empty is not None) else (first_non_empty or 0)
        lines.insert(insert_at, f"Estado: {phase}")

    result = bom + "\n".join(lines)
    if ends_with_newline or not result.endswith("\n"):
        result += "\n"
    return result


def validate_phase_transition(
    *,
    slug: str,
    current_phase: str | None,
    target_phase: str,
    markdown_text: str,
    source_name: str,
    archive_dir: Path,
    config: dict[str, Any],
) -> tuple[bool, list[str]]:
    """Valida reglas de transición, inmutabilidad en archive/ y calidad editorial Etapa 9."""
    errors: list[str] = []
    target = normalize_phase(target_phase)

    store = ArchiveStore(archive_dir)
    existing = store.load_event_by_slug(slug) if archive_dir.is_dir() else None

    if existing is not None and existing.editorial_status == "archived" and target != "archivado":
        errors.append(
            f"{slug}: ya fue archivado inmutablemente en archive/events/; usa un slug nuevo para republicar."
        )
        return False, errors

    if existing is not None and existing.editorial_status in {"published", "legacy_limited"} and target == "borrador":
        errors.append(
            f"{slug}: ya está publicado en archive/events/; para retirarlo del sitio pásalo a fase 'archivado' (no a 'borrador')."
        )
        return False, errors

    if current_phase is not None and current_phase != target:
        allowed = config.get("allowed_transitions", {}).get(current_phase, [])
        if target not in allowed:
            # Permitir retorno a borrador únicamente si el dossier todavía no fue publicado en archive/
            if not (current_phase == "publicado" and target == "borrador" and existing is None):
                errors.append(
                    f"{slug}: transición no permitida ({current_phase} → {target}). "
                    f"Permitidas desde '{current_phase}': {allowed or ['ninguna (fase terminal inmutable)']}."
                )
                return False, errors

    _, parse_errors = parse_dossier_text(
        markdown_text,
        source_path=Path(source_name),
        status_override=target,
    )
    if parse_errors:
        errors.extend(parse_errors)
        return False, errors

    return True, []


def resolve_effective_phase(
    *,
    folder_phase: str,
    header_phase: str | None,
    prev_entry: dict[str, Any] | None,
    source_of_truth: str = "auto",
) -> tuple[str | None, str | None]:
    """Determina la fase efectiva combinando carpeta en Drive, campo Estado: y último estado sincronizado.

    Devuelve (fase_efectiva, mensaje_de_conflicto_o_None).
    """
    # Documentos colocados directamente en la carpeta raíz (EJE GLOBAL — Dossiers) se clasifican por su Estado:
    if folder_phase == "root":
        if header_phase is None:
            if source_of_truth == "header":
                return None, "El campo Estado en el documento no es válido y se solicitó --source-of-truth header."
            return "borrador", None
        return header_phase, None

    if source_of_truth == "folder":
        return folder_phase, None
    if source_of_truth == "header":
        if header_phase is None:
            return None, "El campo Estado en el documento no es válido y se solicitó --source-of-truth header."
        return header_phase, None

    # Modo 'auto'
    if header_phase is None:
        return folder_phase, None
    if folder_phase == header_phase:
        return folder_phase, None

    if prev_entry is not None:
        prev_folder = prev_entry.get("drive_phase")
        prev_header = prev_entry.get("header_phase")
        folder_changed = folder_phase != prev_folder
        header_changed = header_phase != prev_header
        if folder_changed and not header_changed:
            return folder_phase, None
        if header_changed and not folder_changed:
            return header_phase, None
        if folder_changed and header_changed:
            return (
                None,
                f"Conflicto de fase: la carpeta cambió ({prev_folder} → {folder_phase}) y el campo Estado "
                f"también cambió ({prev_header} → {header_phase}). Resuélvelo o usa --source-of-truth folder|header.",
            )
        return folder_phase, None

    # Documento nuevo todavía no registrado en el manifiesto
    if folder_phase == "borrador" and header_phase in {"publicado", "archivado"}:
        return header_phase, None
    return folder_phase, None


def _discover_drive_docs(gateway: DriveGateway, config: dict[str, Any]) -> list[DriveFileEntry]:
    """Escanea las 3 subcarpetas de fase y también la raíz de EJE GLOBAL — Dossiers (ignorando plantillas `_`)."""
    discovered: list[DriveFileEntry] = []
    seen_ids: set[str] = set()
    template_id = str(config.get("template_doc_id") or "")

    phases_cfg: dict[str, dict[str, Any]] = config["phases"]
    for phase in PHASES_ORDER:
        folder_id = phases_cfg[phase]["folder_id"]
        for doc in gateway.list_folder_docs(folder_id):
            if doc.file_id == template_id or doc.file_id in seen_ids:
                continue
            seen_ids.add(doc.file_id)
            discovered.append(
                DriveFileEntry(
                    file_id=doc.file_id,
                    name=doc.name,
                    mime_type=doc.mime_type,
                    modified_time=doc.modified_time,
                    phase=phase,
                )
            )

    root_folder_id = str(config.get("root_folder_id") or "")
    if root_folder_id:
        for doc in gateway.list_folder_docs(root_folder_id):
            if doc.file_id == template_id or doc.file_id in seen_ids:
                continue
            seen_ids.add(doc.file_id)
            discovered.append(
                DriveFileEntry(
                    file_id=doc.file_id,
                    name=doc.name,
                    mime_type=doc.mime_type,
                    modified_time=doc.modified_time,
                    phase="root",
                )
            )

    return discovered


def sync_from_drive(
    *,
    gateway: DriveGateway,
    config_path: Path = DRIVE_CONFIG_PATH,
    dossiers_dir: Path = DOSSIERS_CONTENT_DIR,
    archive_dir: Path = ARCHIVE_DIR,
    root: Path = ROOT,
    articles_json: Path | None = None,
    source_of_truth: str = "auto",
    align_drive: bool = True,
    render: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Sincroniza dossiers desde Google Drive (raíz y las 3 carpetas de fase) hacia contenido/dossiers/, archive/ y el sitio."""
    config = load_drive_config(config_path)
    manifest = load_manifest(dossiers_dir)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    report: dict[str, Any] = {
        "scanned_drive": 0,
        "synced": [],
        "transitions": [],
        "drive_moved": [],
        "doc_header_updated": [],
        "blocked": [],
        "conflicts": [],
        "errors": [],
        "site_sync": None,
    }

    phases_cfg: dict[str, dict[str, Any]] = config["phases"]
    discovered = _discover_drive_docs(gateway, config)

    report["scanned_drive"] = len(discovered)
    seen_slugs: dict[str, str] = {}

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        for entry in discovered:
            exported_file = tmp_path / f"{entry.file_id}.md"
            gateway.export_markdown(entry.file_id, exported_file)
            raw_md = exported_file.read_text(encoding="utf-8")

            # Extraer el estado declarado directamente de la cabecera (incluso si falla Etapa 9)
            raw_meta, _ = _parse_header_and_body(raw_md)
            header_phase: str | None = VALID_STATES.get(_norm_basic(str(raw_meta.get("status") or "borrador")))
            parsed_fallback, _ = parse_dossier_text(
                raw_md,
                source_path=Path(f"{entry.name}.md"),
                status_override="borrador",
            )
            slug = (
                parsed_fallback.slug
                if parsed_fallback is not None
                else _slugify(str(raw_meta.get("slug") or entry.name)) or f"doc-{entry.file_id[:10].lower()}"
            )

            if slug in seen_slugs:
                msg = (
                    f"Slug duplicado en Drive ({slug!r}): documentos {seen_slugs[slug]!r} y {entry.name!r}. "
                    "Asigna un campo 'Slug:' único a cada dossier."
                )
                report["errors"].append(msg)
                continue
            seen_slugs[slug] = entry.name

            prev_manifest = manifest["dossiers"].get(entry.file_id)
            effective_phase, conflict_msg = resolve_effective_phase(
                folder_phase=entry.phase,
                header_phase=header_phase,
                prev_entry=prev_manifest,
                source_of_truth=source_of_truth,
            )
            if conflict_msg or effective_phase is None:
                msg = f"{slug} ({entry.name}): {conflict_msg}"
                report["conflicts"].append(msg)
                report["errors"].append(msg)
                continue

            previous_effective = prev_manifest.get("effective_phase") if prev_manifest else None
            ok, val_errors = validate_phase_transition(
                slug=slug,
                current_phase=previous_effective,
                target_phase=effective_phase,
                markdown_text=raw_md,
                source_name=f"{slug}.md",
                archive_dir=archive_dir,
                config=config,
            )
            if not ok:
                report["blocked"].append({"slug": slug, "doc_id": entry.file_id, "target_phase": effective_phase, "reasons": val_errors})
                report["errors"].extend(val_errors)
                continue

            normalized_md = update_markdown_status(raw_md, effective_phase)
            local_md_path = dossiers_dir / f"{slug}.md"

            if previous_effective and previous_effective != effective_phase:
                report["transitions"].append(
                    {"slug": slug, "from": previous_effective, "to": effective_phase, "doc_id": entry.file_id}
                )
            elif entry.phase != effective_phase or (header_phase and header_phase != effective_phase):
                report["transitions"].append(
                    {"slug": slug, "from": entry.phase if entry.phase != effective_phase else header_phase, "to": effective_phase, "doc_id": entry.file_id}
                )

            final_drive_phase = entry.phase
            final_header_phase = header_phase or effective_phase

            if not dry_run:
                dossiers_dir.mkdir(parents=True, exist_ok=True)
                local_md_path.write_text(normalized_md, encoding="utf-8")

                if align_drive:
                    if entry.phase != effective_phase:
                        target_folder_id = phases_cfg[effective_phase]["folder_id"]
                        gateway.move_file(entry.file_id, target_folder_id)
                        final_drive_phase = effective_phase
                        report["drive_moved"].append(
                            {
                                "slug": slug,
                                "doc_id": entry.file_id,
                                "to_folder": phases_cfg[effective_phase]["folder_name"],
                            }
                        )
                    if header_phase != effective_phase:
                        gateway.update_doc_status(entry.file_id, effective_phase)
                        final_header_phase = effective_phase
                        report["doc_header_updated"].append(
                            {"slug": slug, "doc_id": entry.file_id, "estado": effective_phase}
                        )

                manifest["dossiers"][entry.file_id] = {
                    "doc_id": entry.file_id,
                    "doc_name": entry.name,
                    "slug": slug,
                    "local_file": str(local_md_path.relative_to(root)) if local_md_path.is_relative_to(root) else str(local_md_path),
                    "drive_phase": final_drive_phase,
                    "header_phase": final_header_phase,
                    "effective_phase": effective_phase,
                    "drive_url": doc_edit_url(entry.file_id),
                    "last_synced_utc": now_iso,
                }
            else:
                if align_drive and entry.phase != effective_phase:
                    report["drive_moved"].append(
                        {
                            "slug": slug,
                            "doc_id": entry.file_id,
                            "to_folder": phases_cfg[effective_phase]["folder_name"],
                            "dry_run": True,
                        }
                    )
                if align_drive and header_phase != effective_phase:
                    report["doc_header_updated"].append(
                        {"slug": slug, "doc_id": entry.file_id, "estado": effective_phase, "dry_run": True}
                    )

            report["synced"].append({"slug": slug, "phase": effective_phase, "doc_id": entry.file_id})

    if not dry_run and discovered:
        save_manifest(dossiers_dir, manifest)

    site_report = sync_dossiers(
        dossiers_dir=dossiers_dir,
        archive_dir=archive_dir,
        root=root,
        articles_json=articles_json,
        render=render,
        dry_run=dry_run,
    )
    report["site_sync"] = site_report
    if site_report.get("errors"):
        report["errors"].extend(site_report["errors"])

    return report


def _locate_target_dossier(
    *,
    target: str,
    gateway: DriveGateway | None,
    config: dict[str, Any],
    dossiers_dir: Path,
    manifest: dict[str, Any],
) -> tuple[str | None, DriveFileEntry | None, Path | None]:
    """Localiza un dossier por slug, nombre de archivo o doc_id en Drive/manifiesto/disco."""
    clean_target = target.strip()
    target_slug = _slugify(Path(clean_target).stem if clean_target.endswith(".md") else clean_target)

    # 1. Buscar en Drive en vivo si hay gateway (subcarpetas de fase + raíz)
    if gateway is not None:
        all_drive_entries = _discover_drive_docs(gateway, config)
        for entry in all_drive_entries:
            tracked = manifest["dossiers"].get(entry.file_id, {})
            if (
                entry.file_id == clean_target
                or tracked.get("slug") == target_slug
                or _slugify(entry.name) == target_slug
            ):
                slug = tracked.get("slug") or target_slug
                return slug, entry, dossiers_dir / f"{slug}.md"

        # 1b. Respaldo: inspeccionar campo Slug interno de documentos nuevos aún no registrados en el manifiesto
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            for entry in all_drive_entries:
                if entry.file_id in manifest["dossiers"]:
                    continue
                exported = tmp_path / f"{entry.file_id}.md"
                gateway.export_markdown(entry.file_id, exported)
                probe, _ = parse_dossier_text(
                    exported.read_text(encoding="utf-8"),
                    source_path=Path(f"{entry.name}.md"),
                    status_override="borrador",
                )
                if probe is not None and probe.slug == target_slug:
                    return probe.slug, entry, dossiers_dir / f"{probe.slug}.md"

    # 2. Buscar en manifiesto por doc_id o slug
    for doc_id, info in manifest["dossiers"].items():
        if doc_id == clean_target or info.get("slug") == target_slug:
            slug = str(info.get("slug") or target_slug)
            local_path = dossiers_dir / f"{slug}.md"
            return slug, None, local_path if local_path.is_file() else None

    # 3. Buscar en contenido/dossiers/*.md
    candidate = dossiers_dir / f"{target_slug}.md"
    if candidate.is_file():
        return target_slug, None, candidate

    if dossiers_dir.is_dir():
        for p in sorted(dossiers_dir.glob("*.md")):
            if p.name.startswith("_") or p.name.lower() == "readme.md":
                continue
            parsed, _ = parse_dossier_text(p.read_text(encoding="utf-8"), source_path=p, status_override="borrador")
            if parsed is not None and parsed.slug == target_slug:
                return parsed.slug, None, p

    return None, None, None


def advance_dossier(
    *,
    target: str,
    to_phase: str | None = None,
    use_next: bool = False,
    gateway: DriveGateway | None = None,
    config_path: Path = DRIVE_CONFIG_PATH,
    dossiers_dir: Path = DOSSIERS_CONTENT_DIR,
    archive_dir: Path = ARCHIVE_DIR,
    root: Path = ROOT,
    articles_json: Path | None = None,
    render: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Pasa un dossier específico de una fase a la siguiente (o a una fase destino), sincronizando Drive + repo + sitio."""
    if not to_phase and not use_next:
        raise ValueError("Especifica --to <borrador|publicado|archivado> o --next.")

    config = load_drive_config(config_path)
    manifest = load_manifest(dossiers_dir)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    slug, drive_entry, local_path = _locate_target_dossier(
        target=target,
        gateway=gateway,
        config=config,
        dossiers_dir=dossiers_dir,
        manifest=manifest,
    )
    if slug is None and drive_entry is None and local_path is None:
        return {
            "ok": False,
            "errors": [f"No se encontró ningún dossier para {target!r} en Drive ni en {dossiers_dir}."],
        }

    # Cargar texto fuente más reciente (desde Drive si está vinculado, si no desde disco)
    if drive_entry is not None and gateway is not None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_file = Path(tmp_dir) / f"{drive_entry.file_id}.md"
            gateway.export_markdown(drive_entry.file_id, tmp_file)
            raw_md = tmp_file.read_text(encoding="utf-8")
        parsed_probe, _ = parse_dossier_text(raw_md, source_path=Path(f"{drive_entry.name}.md"), status_override="borrador")
        if parsed_probe is not None:
            slug = parsed_probe.slug
            local_path = dossiers_dir / f"{slug}.md"
        if drive_entry.phase == "root":
            raw_meta, _ = _parse_header_and_body(raw_md)
            current_phase = VALID_STATES.get(_norm_basic(str(raw_meta.get("status") or "borrador"))) or "borrador"
        else:
            current_phase = drive_entry.phase
    elif local_path is not None and local_path.is_file():
        raw_md = local_path.read_text(encoding="utf-8")
        parsed_curr, _ = parse_dossier_text(raw_md, source_path=local_path)
        if parsed_curr is None:
            parsed_curr, _ = parse_dossier_text(raw_md, source_path=local_path, status_override="borrador")
        current_phase = parsed_curr.status if parsed_curr is not None else "borrador"
    else:
        return {
            "ok": False,
            "errors": [f"No se encontró contenido Markdown disponible para {target!r}."],
        }

    assert slug is not None
    if use_next:
        next_phase = config["phases"][current_phase].get("next_phase")
        if not next_phase:
            return {
                "ok": False,
                "slug": slug,
                "from": current_phase,
                "errors": [f"{slug}: ya se encuentra en fase final '{current_phase}' (no existe fase siguiente)."],
            }
        target_phase = str(next_phase)
    else:
        assert to_phase is not None
        target_phase = normalize_phase(to_phase)

    ok, val_errors = validate_phase_transition(
        slug=slug,
        current_phase=current_phase,
        target_phase=target_phase,
        markdown_text=raw_md,
        source_name=f"{slug}.md",
        archive_dir=archive_dir,
        config=config,
    )
    if not ok:
        return {
            "ok": False,
            "slug": slug,
            "from": current_phase,
            "to": target_phase,
            "errors": val_errors,
        }

    updated_md = update_markdown_status(raw_md, target_phase)
    target_local_path = local_path or (dossiers_dir / f"{slug}.md")

    result: dict[str, Any] = {
        "ok": True,
        "slug": slug,
        "from": current_phase,
        "to": target_phase,
        "dry_run": dry_run,
        "drive_moved": False,
        "doc_header_updated": False,
        "local_file": str(target_local_path),
        "errors": [],
    }

    if not dry_run:
        dossiers_dir.mkdir(parents=True, exist_ok=True)
        target_local_path.write_text(updated_md, encoding="utf-8")

        if drive_entry is not None and gateway is not None:
            target_folder_id = config["phases"][target_phase]["folder_id"]
            gateway.update_doc_status(drive_entry.file_id, target_phase)
            result["doc_header_updated"] = True
            if drive_entry.phase != target_phase:
                gateway.move_file(drive_entry.file_id, target_folder_id)
                result["drive_moved"] = True
            manifest["dossiers"][drive_entry.file_id] = {
                "doc_id": drive_entry.file_id,
                "doc_name": drive_entry.name,
                "slug": slug,
                "local_file": str(target_local_path.relative_to(root)) if target_local_path.is_relative_to(root) else str(target_local_path),
                "drive_phase": target_phase,
                "header_phase": target_phase,
                "effective_phase": target_phase,
                "drive_url": doc_edit_url(drive_entry.file_id),
                "last_synced_utc": now_iso,
            }
            save_manifest(dossiers_dir, manifest)

    site_report = sync_dossiers(
        dossiers_dir=dossiers_dir,
        archive_dir=archive_dir,
        root=root,
        articles_json=articles_json,
        render=render,
        dry_run=dry_run,
    )
    result["site_sync"] = site_report
    if site_report.get("errors"):
        result["ok"] = False
        result["errors"].extend(site_report["errors"])

    return result


def create_draft_dossier(
    *,
    title: str,
    region: str,
    subtitle: str = "Síntesis pendiente de redacción.",
    slug: str | None = None,
    date_str: str | None = None,
    gateway: DriveGateway | None = None,
    config_path: Path = DRIVE_CONFIG_PATH,
    dossiers_dir: Path = DOSSIERS_CONTENT_DIR,
    root: Path = ROOT,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Crea un nuevo borrador en la fase 'borrador' (Drive carpeta Borradores + copia local)."""
    config = load_drive_config(config_path)
    alias_to_key, _ = _load_region_lookup()
    region_key = alias_to_key.get(_norm_basic(region), "")
    if not region_key:
        raise ValueError(f"Región no reconocida ({region!r}).")

    final_slug = _slugify(slug or title)
    if not final_slug:
        raise ValueError("No se pudo derivar un slug válido para el dossier.")

    final_date = date_str or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    local_path = dossiers_dir / f"{final_slug}.md"

    template_md = (
        f"Título: {title}\n"
        f"Subtítulo: {subtitle}\n"
        f"Región: {region_key}\n"
        f"Estado: borrador\n"
        f"Fecha: {final_date}\n"
        f"Tiempo de lectura: 8 min\n"
        f"Autor: EJE GLOBAL Dossier\n"
        f"Slug: {final_slug}\n"
        "Fuentes:\n"
        "- Agencia o institución de referencia | https://ejemplo.org/informe-primario\n"
        "- Medio internacional de contraste | https://ejemplo.org/reporte-contraste\n"
        "\n---\n\n"
        "## Contexto y planteamiento\n\n"
        "Escribe aquí el desarrollo inicial del dossier en párrafos claros, sobrios y verificables.\n\n"
        "## Implicaciones geopolíticas y variables abiertas\n\n"
        "Desarrolla los actores involucrados y las variables abiertas sin lenguaje predictivo determinista.\n"
    )

    result: dict[str, Any] = {
        "ok": True,
        "slug": final_slug,
        "phase": "borrador",
        "local_file": str(local_path),
        "doc_id": None,
        "drive_url": None,
        "dry_run": dry_run,
    }

    if dry_run:
        return result

    dossiers_dir.mkdir(parents=True, exist_ok=True)
    local_path.write_text(template_md, encoding="utf-8")

    if gateway is not None:
        template_id = config["template_doc_id"]
        drafts_folder_id = config["phases"]["borrador"]["folder_id"]
        new_doc_id = gateway.copy_file(template_id, title, drafts_folder_id)
        gateway.replace_doc_fields(
            new_doc_id,
            [
                ("Título del dossier estratégico", title),
                (
                    "Síntesis de una o dos frases que explique el foco del dossier y su importancia geopolítica.",
                    subtitle,
                ),
                ("Región: oriente-medio", f"Región: {region_key}"),
                ("Fecha: 2026-12-22", f"Fecha: {final_date}"),
                ("ejemplo-slug-del-dossier", final_slug),
            ],
        )
        manifest = load_manifest(dossiers_dir)
        manifest["dossiers"][new_doc_id] = {
            "doc_id": new_doc_id,
            "doc_name": title,
            "slug": final_slug,
            "local_file": str(local_path.relative_to(root)) if local_path.is_relative_to(root) else str(local_path),
            "drive_phase": "borrador",
            "header_phase": "borrador",
            "effective_phase": "borrador",
            "drive_url": doc_edit_url(new_doc_id),
            "last_synced_utc": now_iso,
        }
        save_manifest(dossiers_dir, manifest)
        result["doc_id"] = new_doc_id
        result["drive_url"] = doc_edit_url(new_doc_id)

    return result


def get_lifecycle_status(
    *,
    gateway: DriveGateway | None = None,
    config_path: Path = DRIVE_CONFIG_PATH,
    dossiers_dir: Path = DOSSIERS_CONTENT_DIR,
    archive_dir: Path = ARCHIVE_DIR,
) -> dict[str, Any]:
    """Genera el tablero de estado por fase de todos los dossiers en Drive, contenido/dossiers/ y archive/."""
    config = load_drive_config(config_path)
    manifest = load_manifest(dossiers_dir)
    store = ArchiveStore(archive_dir)

    board: dict[str, dict[str, Any]] = {}

    # 1. Dossiers en archive/events/
    if archive_dir.is_dir():
        for ev in store.load_all_events():
            if not ev.is_dossier:
                continue
            is_live = ev.editorial_status in {"published", "legacy_limited"}
            board[ev.slug] = {
                "slug": ev.slug,
                "title": ev.headline,
                "region": ev.primary_region,
                "drive_phase": None,
                "local_phase": None,
                "archive_status": ev.editorial_status,
                "doc_id": None,
                "drive_url": None,
                "next_phase": "archivado" if is_live else None,
                "ready_for_publish": is_live,
                "validation_issues": [],
            }

    # 2. Archivos locales contenido/dossiers/*.md
    if dossiers_dir.is_dir():
        for md_path in sorted(dossiers_dir.glob("*.md")):
            if md_path.name.startswith("_") or md_path.name.lower() == "readme.md":
                continue
            raw_md = md_path.read_text(encoding="utf-8")
            parsed, errs = parse_dossier_text(raw_md, source_path=md_path)
            probe = parsed
            if probe is None:
                probe, _ = parse_dossier_text(raw_md, source_path=md_path, status_override="borrador")
            slug = probe.slug if probe is not None else _slugify(md_path.stem)
            local_phase = parsed.status if parsed is not None else None
            _, pub_errs = parse_dossier_text(raw_md, source_path=md_path, status_override="publicado")
            entry = board.setdefault(
                slug,
                {
                    "slug": slug,
                    "title": probe.title if probe else md_path.stem,
                    "region": probe.region if probe else "",
                    "drive_phase": None,
                    "local_phase": None,
                    "archive_status": None,
                    "doc_id": None,
                    "drive_url": None,
                    "next_phase": None,
                    "ready_for_publish": False,
                    "validation_issues": [],
                },
            )
            entry["local_phase"] = local_phase
            if probe is not None:
                entry["title"] = probe.title
                entry["region"] = probe.region
            entry["next_phase"] = config["phases"].get(local_phase or "borrador", {}).get("next_phase")
            entry["ready_for_publish"] = len(pub_errs) == 0
            entry["validation_issues"] = list(dict.fromkeys([*errs, *pub_errs]))

    # 3. Enriquecer con Drive en vivo si está conectado (subcarpetas de fase + raíz)
    drive_counts = {phase: 0 for phase in PHASES_ORDER}
    root_unclassified = 0
    if gateway is not None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            for doc in _discover_drive_docs(gateway, config):
                if doc.phase in drive_counts:
                    drive_counts[doc.phase] += 1
                else:
                    root_unclassified += 1
                exported = tmp_path / f"{doc.file_id}.md"
                gateway.export_markdown(doc.file_id, exported)
                raw_md = exported.read_text(encoding="utf-8")
                raw_meta, _ = _parse_header_and_body(raw_md)
                header_phase = VALID_STATES.get(_norm_basic(str(raw_meta.get("status") or "borrador"))) or "borrador"
                probe, _ = parse_dossier_text(raw_md, source_path=Path(f"{doc.name}.md"), status_override="borrador")
                tracked = manifest["dossiers"].get(doc.file_id, {})
                slug = (
                    probe.slug
                    if probe is not None
                    else str(tracked.get("slug") or _slugify(doc.name) or doc.file_id)
                )
                _, pub_errs = parse_dossier_text(raw_md, source_path=Path(f"{slug}.md"), status_override="publicado")
                entry = board.setdefault(
                    slug,
                    {
                        "slug": slug,
                        "title": probe.title if probe else doc.name,
                        "region": probe.region if probe else "",
                        "drive_phase": None,
                        "local_phase": None,
                        "archive_status": None,
                        "doc_id": None,
                        "drive_url": None,
                        "next_phase": None,
                        "ready_for_publish": False,
                        "validation_issues": [],
                    },
                )
                effective_for_next = header_phase if doc.phase == "root" else doc.phase
                entry["drive_phase"] = doc.phase
                entry["doc_id"] = doc.file_id
                entry["drive_url"] = doc_edit_url(doc.file_id)
                entry["next_phase"] = config["phases"][effective_for_next].get("next_phase")
                entry["ready_for_publish"] = len(pub_errs) == 0
                entry["validation_issues"] = pub_errs

    total_counts = {phase: 0 for phase in PHASES_ORDER}
    for item in board.values():
        eff_drive = item["drive_phase"] if item["drive_phase"] in total_counts else None
        eff = eff_drive or item["local_phase"] or (
            "publicado" if item["archive_status"] in {"published", "legacy_limited"} else (
                "archivado" if item["archive_status"] == "archived" else "borrador"
            )
        )
        if eff in total_counts:
            total_counts[eff] += 1

    return {
        "root_folder": {
            "name": config["root_folder_name"],
            "id": config["root_folder_id"],
            "url": folder_url(config["root_folder_id"]),
            "unclassified_count": root_unclassified,
        },
        "phases": {
            phase: {
                "folder_name": meta["folder_name"],
                "folder_id": meta["folder_id"],
                "url": folder_url(meta["folder_id"]),
                "drive_count": drive_counts[phase],
                "count": total_counts[phase],
            }
            for phase, meta in config["phases"].items()
        },
        "dossiers": sorted(board.values(), key=lambda x: x["slug"]),
    }


def _print_status_table(data: dict[str, Any]) -> None:
    print(f"Carpeta Drive: {data['root_folder']['name']} ({data['root_folder']['url']})")
    for phase in PHASES_ORDER:
        info = data["phases"][phase]
        print(
            f"  - {info['folder_name']} [{phase}]: {info['drive_count']} en Drive "
            f"({info['count']} en total) — {info['url']}"
        )
    print()
    if not data["dossiers"]:
        print("No hay dossiers registrados.")
        return
    for item in data["dossiers"]:
        ready_tag = "LISTO" if item["ready_for_publish"] else "PENDIENTE"
        print(
            f"* {item['slug']} | drive={item['drive_phase'] or '-'} | local={item['local_phase'] or '-'} "
            f"| archive={item['archive_status'] or '-'} | siguiente={item['next_phase'] or '-'} | etapa9={ready_tag}"
        )
        for issue in item["validation_issues"]:
            print(f"    ! {issue}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Automatización de fases de Dossiers (Borradores → Publicados → Archivados) entre Google Drive y EJE GLOBAL."
    )
    parser.add_argument("--config", type=Path, default=DRIVE_CONFIG_PATH, help="Ruta a config/drive_dossiers.json.")
    parser.add_argument("--dossiers-dir", type=Path, default=DOSSIERS_CONTENT_DIR, help="Directorio local de dossiers Markdown.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Muestra el tablero de fases y validación Etapa 9 de cada dossier.")
    p_status.add_argument("--local-only", action="store_true", help="No consulta Google Drive; inspecciona solo repo y archive/.")
    p_status.add_argument("--json", action="store_true", dest="as_json", help="Imprime salida en JSON.")

    p_sync = sub.add_parser("sync-drive", help="Sincroniza las 3 carpetas de Drive hacia el repo, alinea fases y compila el sitio.")
    p_sync.add_argument(
        "--source-of-truth",
        choices=("auto", "folder", "header"),
        default="auto",
        help="Origen de verdad cuando carpeta y campo Estado difieren (default: auto).",
    )
    p_sync.add_argument("--no-align-drive", action="store_true", help="No mueve archivos ni edita Estado: en Drive.")
    p_sync.add_argument("--dry-run", action="store_true", help="Simula la sincronización sin modificar Drive ni disco.")
    p_sync.add_argument("--no-render", action="store_true", help="No regenera HTMLs tras actualizar archive/.")

    p_move = sub.add_parser("move", aliases=["advance"], help="Pasa un dossier específico a otra fase (o a la fase siguiente con --next).")
    p_move.add_argument("target", help="Slug, archivo .md o ID del Google Doc.")
    group = p_move.add_mutually_exclusive_group(required=True)
    group.add_argument("--to", choices=PHASES_ORDER, help="Fase destino.")
    group.add_argument("--next", action="store_true", dest="use_next", help="Avanza automáticamente a la fase siguiente.")
    p_move.add_argument("--local-only", action="store_true", help="Opera únicamente en contenido/dossiers/ sin tocar Drive.")
    p_move.add_argument("--dry-run", action="store_true", help="Valida la transición sin escribir cambios.")
    p_move.add_argument("--no-render", action="store_true", help="No regenera HTMLs tras actualizar archive/.")

    p_new = sub.add_parser("new", help="Crea un nuevo borrador en Drive (Borradores/) y contenido/dossiers/.")
    p_new.add_argument("--title", required=True, help="Título del dossier.")
    p_new.add_argument("--region", required=True, help="Región (ej. oriente-medio, indo-pacifico, global).")
    p_new.add_argument("--subtitle", default="Síntesis pendiente de redacción.", help="Subtítulo / bajada.")
    p_new.add_argument("--slug", default=None, help="Slug opcional (por defecto se deriva del título).")
    p_new.add_argument("--date", default=None, help="Fecha YYYY-MM-DD (por defecto hoy UTC).")
    p_new.add_argument("--local-only", action="store_true", help="Crea solo el archivo local sin copiar plantilla en Drive.")
    p_new.add_argument("--dry-run", action="store_true", help="Simula la creación sin escribir cambios.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "status":
        gw: DriveGateway | None = None if args.local_only else CliDriveGateway()
        data = get_lifecycle_status(
            gateway=gw,
            config_path=args.config,
            dossiers_dir=args.dossiers_dir,
        )
        if args.as_json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            _print_status_table(data)
        return 0

    if args.command == "sync-drive":
        gw = CliDriveGateway()
        report = sync_from_drive(
            gateway=gw,
            config_path=args.config,
            dossiers_dir=args.dossiers_dir,
            source_of_truth=args.source_of_truth,
            align_drive=not args.no_align_drive,
            render=not args.no_render,
            dry_run=args.dry_run,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if report["errors"] else 0

    if args.command in {"move", "advance"}:
        gw = None if args.local_only else CliDriveGateway()
        res = advance_dossier(
            target=args.target,
            to_phase=args.to,
            use_next=args.use_next,
            gateway=gw,
            config_path=args.config,
            dossiers_dir=args.dossiers_dir,
            render=not args.no_render,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.command == "new":
        gw = None if args.local_only else CliDriveGateway()
        res = create_draft_dossier(
            title=args.title,
            region=args.region,
            subtitle=args.subtitle,
            slug=args.slug,
            date_str=args.date,
            gateway=gw,
            config_path=args.config,
            dossiers_dir=args.dossiers_dir,
            dry_run=args.dry_run,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
