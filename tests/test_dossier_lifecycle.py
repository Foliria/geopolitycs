"""Pruebas unitarias para la automatización de fases de dossiers entre Google Drive y EJE GLOBAL."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from eje_global.archive.store import ArchiveStore
from scripts.dossier_lifecycle import (
    GDOC_MIME,
    DriveFileEntry,
    advance_dossier,
    create_draft_dossier,
    get_lifecycle_status,
    sync_from_drive,
    update_markdown_status,
)


def _sample_dossier_md(
    *,
    title: str = "Corredor del Mar Rojo y seguridad marítima",
    subtitle: str = "La interrupción parcial del tránsito por Bab el-Mandeb altera rutas y seguros marítimos internacionales.",
    region: str = "Oriente Medio",
    status: str = "borrador",
    slug: str = "corredor-mar-rojo",
    body_extra: str = "",
) -> str:
    return f"""**Título:** {title}  
**Subtítulo:** {subtitle}  
**Región:** {region}  
**Estado:** {status}  
**Fecha:** 2026-12-22  
**Tiempo de lectura:** 7 min  
**Autor:** EJE GLOBAL Dossier  
**Slug:** {slug}  
**Fuentes:**

* Organización Marítima Internacional \\| https\\://www.imo.org/red-sea-brief  
* UNCTAD \\| https\\://unctad.org/red-sea-trade

## Contexto estratégico

El estrecho de Bab el-Mandeb conecta el océano Índico con el canal de Suez y concentra una fracción crítica del tráfico de contenedores y energía entre Asia y Europa.

## Variables diplomáticas y económicas

El desvío por el cabo de Buena Esperanza incrementa tiempos de tránsito y primas de seguro, mientras las misiones navales multinacionales buscan sostener la libertad de navegación.{body_extra}
"""


class FakeDriveGateway:
    """Doble en memoria de Google Drive + Google Docs para pruebas deterministas."""

    def __init__(self, folders: dict[str, str]) -> None:
        self.folders = folders  # folder_id -> phase
        self.docs: dict[str, dict[str, Any]] = {}  # doc_id -> {name, folder_id, content}
        self.moves: list[tuple[str, str]] = []
        self.status_updates: list[tuple[str, str]] = []
        self._seq = 0

    def add_doc(self, doc_id: str, name: str, folder_id: str, content: str) -> None:
        self.docs[doc_id] = {"name": name, "folder_id": folder_id, "content": content}

    def list_folder_docs(self, folder_id: str) -> list[DriveFileEntry]:
        out: list[DriveFileEntry] = []
        for doc_id, info in sorted(self.docs.items()):
            if info["folder_id"] != folder_id:
                continue
            name = info["name"]
            if name.startswith("_") or name.lower() in {"readme", "readme.md"}:
                continue
            out.append(DriveFileEntry(file_id=doc_id, name=name, mime_type=GDOC_MIME))
        return out

    def export_markdown(self, file_id: str, dest_path: Path) -> None:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_text(self.docs[file_id]["content"], encoding="utf-8")

    def move_file(self, file_id: str, target_folder_id: str) -> None:
        self.docs[file_id]["folder_id"] = target_folder_id
        self.moves.append((file_id, target_folder_id))

    def copy_file(self, file_id: str, new_name: str, parent_folder_id: str) -> str:
        self._seq += 1
        new_id = f"doc_copy_{self._seq}"
        template_content = self.docs[file_id]["content"]
        self.docs[new_id] = {"name": new_name, "folder_id": parent_folder_id, "content": template_content}
        return new_id

    def update_doc_status(self, file_id: str, new_status: str) -> None:
        self.docs[file_id]["content"] = update_markdown_status(self.docs[file_id]["content"], new_status)
        self.status_updates.append((file_id, new_status))

    def replace_doc_fields(self, file_id: str, replacements: list[tuple[str, str]]) -> None:
        content = self.docs[file_id]["content"]
        for old_text, new_text in replacements:
            content = content.replace(old_text, new_text, 1)
        self.docs[file_id]["content"] = content


def _write_test_config(tmp_root: Path) -> Path:
    cfg = {
        "root_folder_id": "folder_root",
        "root_folder_name": "EJE GLOBAL - Dossiers",
        "template_doc_id": "doc_template",
        "template_doc_name": "_Plantilla Dossier — EJE GLOBAL",
        "phases": {
            "borrador": {"folder_id": "folder_borradores", "folder_name": "Borradores", "order": 1, "next_phase": "publicado"},
            "publicado": {"folder_id": "folder_publicados", "folder_name": "Publicados", "order": 2, "next_phase": "archivado"},
            "archivado": {"folder_id": "folder_archivados", "folder_name": "Archivados", "order": 3, "next_phase": None},
        },
        "allowed_transitions": {
            "borrador": ["publicado", "archivado"],
            "publicado": ["archivado"],
            "archivado": [],
        },
    }
    cfg_path = tmp_root / "config" / "drive_dossiers.json"
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg_path


class DossierLifecycleTests(unittest.TestCase):
    def test_update_markdown_status_only_touches_header(self) -> None:
        raw = _sample_dossier_md(
            status="borrador",
            body_extra="\n\nEstado: borrador mencionado en el cuerpo narrativo.",
        )
        updated = update_markdown_status(raw, "publicado")
        self.assertIn("**Estado:** publicado", updated)
        self.assertIn("Estado: borrador mencionado en el cuerpo narrativo.", updated)

    def test_sync_from_drive_full_three_phase_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            cfg_path = _write_test_config(tmp_root)
            dossiers_dir = tmp_root / "contenido" / "dossiers"
            archive_dir = tmp_root / "archive"
            articles_json = tmp_root / "data" / "articles.json"

            gw = FakeDriveGateway(
                {
                    "folder_borradores": "borrador",
                    "folder_publicados": "publicado",
                    "folder_archivados": "archivado",
                }
            )
            # La plantilla con guion bajo debe ignorarse siempre
            gw.add_doc("doc_template", "_Plantilla Dossier — EJE GLOBAL", "folder_borradores", _sample_dossier_md())
            gw.add_doc("doc_1", "Corredor del Mar Rojo", "folder_borradores", _sample_dossier_md(status="borrador"))

            # Fase 1: Borrador en Borradores/
            rep1 = sync_from_drive(
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertEqual(rep1["errors"], [])
            self.assertEqual(rep1["scanned_drive"], 1)
            self.assertEqual(rep1["synced"], [{"slug": "corredor-mar-rojo", "phase": "borrador", "doc_id": "doc_1"}])
            self.assertTrue((dossiers_dir / "corredor-mar-rojo.md").is_file())
            self.assertFalse(articles_json.exists())

            # Fase 2: Usuario mueve el archivo en Drive de Borradores → Publicados (sin editar Estado:)
            gw.docs["doc_1"]["folder_id"] = "folder_publicados"
            rep2 = sync_from_drive(
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertEqual(rep2["errors"], [])
            self.assertEqual(rep2["doc_header_updated"], [{"slug": "corredor-mar-rojo", "doc_id": "doc_1", "estado": "publicado"}])
            self.assertIn("**Estado:** publicado", gw.docs["doc_1"]["content"])
            self.assertEqual(rep2["site_sync"]["published"], ["corredor-mar-rojo"])
            projected = json.loads(articles_json.read_text(encoding="utf-8"))
            self.assertEqual(len(projected), 1)
            self.assertEqual(projected[0]["slug"], "corredor-mar-rojo")

            # Fase 3: Usuario cambia Estado: archivado dentro del Doc (aún en Publicados)
            gw.docs["doc_1"]["content"] = update_markdown_status(gw.docs["doc_1"]["content"], "archivado")
            rep3 = sync_from_drive(
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertEqual(rep3["errors"], [])
            self.assertEqual(gw.docs["doc_1"]["folder_id"], "folder_archivados")
            self.assertEqual(rep3["drive_moved"][0]["to_folder"], "Archivados")
            self.assertEqual(rep3["site_sync"]["archived"], ["corredor-mar-rojo"])
            store = ArchiveStore(archive_dir)
            ev = store.load_event_by_slug("corredor-mar-rojo")
            assert ev is not None
            self.assertEqual(ev.editorial_status, "archived")
            self.assertEqual(len(ev.corrections), 1)
            self.assertEqual(json.loads(articles_json.read_text(encoding="utf-8")), [])

            # Regla de inmutabilidad: intentar devolverlo a Publicados debe bloquearse
            gw.docs["doc_1"]["folder_id"] = "folder_publicados"
            rep4 = sync_from_drive(
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertTrue(len(rep4["blocked"]) == 1)
            self.assertTrue(any("archivado inmutablemente" in e for e in rep4["errors"]))

    def test_stage9_gate_blocks_invalid_promotion_to_publicado(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            cfg_path = _write_test_config(tmp_root)
            dossiers_dir = tmp_root / "contenido" / "dossiers"
            archive_dir = tmp_root / "archive"
            articles_json = tmp_root / "data" / "articles.json"

            gw = FakeDriveGateway(
                {
                    "folder_borradores": "borrador",
                    "folder_publicados": "publicado",
                    "folder_archivados": "archivado",
                }
            )
            bad_md = _sample_dossier_md(
                status="publicado",
                slug="dossier-determinista",
                body_extra=" Esto inevitablemente provocará el colapso total del comercio.",
            )
            gw.add_doc("doc_bad", "Dossier Determinista", "folder_borradores", bad_md)

            rep = sync_from_drive(
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertEqual(len(rep["blocked"]), 1)
            self.assertTrue(any("predictivo determinista" in e for e in rep["errors"]))
            # No se movió en Drive ni se publicó
            self.assertEqual(gw.docs["doc_bad"]["folder_id"], "folder_borradores")
            self.assertFalse(articles_json.exists())

    def test_conflict_detected_when_both_folder_and_header_diverge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            cfg_path = _write_test_config(tmp_root)
            dossiers_dir = tmp_root / "contenido" / "dossiers"
            archive_dir = tmp_root / "archive"
            articles_json = tmp_root / "data" / "articles.json"

            gw = FakeDriveGateway(
                {
                    "folder_borradores": "borrador",
                    "folder_publicados": "publicado",
                    "folder_archivados": "archivado",
                }
            )
            gw.add_doc("doc_c", "Dossier Conflicto", "folder_borradores", _sample_dossier_md(slug="dossier-conflicto"))
            sync_from_drive(
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )

            # Ambos cambian a fases distintas
            gw.docs["doc_c"]["folder_id"] = "folder_publicados"
            gw.docs["doc_c"]["content"] = update_markdown_status(gw.docs["doc_c"]["content"], "archivado")
            rep_conflict = sync_from_drive(
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertEqual(len(rep_conflict["conflicts"]), 1)
            self.assertTrue(any("Conflicto de fase" in e for e in rep_conflict["errors"]))

            # Resolviendo explícitamente con source_of_truth="folder"
            rep_resolved = sync_from_drive(
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                source_of_truth="folder",
                render=False,
            )
            self.assertEqual(rep_resolved["errors"], [])
            self.assertEqual(rep_resolved["site_sync"]["published"], ["dossier-conflicto"])

    def test_advance_next_and_new_and_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            cfg_path = _write_test_config(tmp_root)
            dossiers_dir = tmp_root / "contenido" / "dossiers"
            archive_dir = tmp_root / "archive"
            articles_json = tmp_root / "data" / "articles.json"

            gw = FakeDriveGateway(
                {
                    "folder_borradores": "borrador",
                    "folder_publicados": "publicado",
                    "folder_archivados": "archivado",
                }
            )
            gw.add_doc(
                "doc_template",
                "_Plantilla Dossier — EJE GLOBAL",
                "folder_root",
                "Título: Título del dossier estratégico\n"
                "Subtítulo: Síntesis de una o dos frases que explique el foco del dossier y su importancia geopolítica.\n"
                "Región: oriente-medio\n"
                "Estado: borrador\n"
                "Fecha: 2026-12-22\n"
                "Slug: ejemplo-slug-del-dossier\n"
                "Fuentes:\n"
                "- Referencia | https://ejemplo.org/a\n\n"
                "## Contexto\n\nPrimer párrafo completo sobre energía y rutas.\n\n"
                "## Variables abiertas\n\nSegundo párrafo completo sobre diplomacia y comercio.\n",
            )

            created = create_draft_dossier(
                title="Corredor Energético del Cáucaso",
                region="europa-eurasia",
                subtitle="Infraestructuras de gas y electricidad entre el mar Caspio y Europa sudoriental.",
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                root=tmp_root,
            )
            self.assertTrue(created["ok"])
            self.assertEqual(created["slug"], "corredor-energetico-del-caucaso")
            doc_id = created["doc_id"]
            self.assertEqual(gw.docs[doc_id]["folder_id"], "folder_borradores")

            # Verificar status antes de promover
            st = get_lifecycle_status(
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
            )
            self.assertEqual(st["phases"]["borrador"]["drive_count"], 1)
            self.assertEqual(st["dossiers"][0]["ready_for_publish"], True)

            # Dry-run de advance --next no debe mutar Drive ni publicar
            dry = advance_dossier(
                target="corredor-energetico-del-caucaso",
                use_next=True,
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
                dry_run=True,
            )
            self.assertTrue(dry["ok"])
            self.assertEqual(dry["to"], "publicado")
            self.assertEqual(gw.docs[doc_id]["folder_id"], "folder_borradores")
            self.assertFalse(articles_json.exists())

            # Advance real: borrador → publicado
            res1 = advance_dossier(
                target="corredor-energetico-del-caucaso",
                use_next=True,
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertTrue(res1["ok"])
            self.assertTrue(res1["drive_moved"])
            self.assertEqual(gw.docs[doc_id]["folder_id"], "folder_publicados")
            self.assertEqual(res1["site_sync"]["published"], ["corredor-energetico-del-caucaso"])

            # Advance real: publicado → archivado
            res2 = advance_dossier(
                target="corredor-energetico-del-caucaso",
                use_next=True,
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertTrue(res2["ok"])
            self.assertEqual(gw.docs[doc_id]["folder_id"], "folder_archivados")
            self.assertEqual(res2["site_sync"]["archived"], ["corredor-energetico-del-caucaso"])

            # No existe fase siguiente tras archivado
            res3 = advance_dossier(
                target="corredor-energetico-del-caucaso",
                use_next=True,
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertFalse(res3["ok"])
            self.assertTrue(any("fase final" in e for e in res3["errors"]))

    def test_advance_local_only_mode_for_github_actions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            cfg_path = _write_test_config(tmp_root)
            dossiers_dir = tmp_root / "contenido" / "dossiers"
            archive_dir = tmp_root / "archive"
            articles_json = tmp_root / "data" / "articles.json"
            dossiers_dir.mkdir(parents=True)
            (dossiers_dir / "corredor-mar-rojo.md").write_text(
                _sample_dossier_md(status="borrador"), encoding="utf-8"
            )

            res = advance_dossier(
                target="corredor-mar-rojo",
                use_next=True,
                gateway=None,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["from"], "borrador")
            self.assertEqual(res["to"], "publicado")
            self.assertEqual(res["site_sync"]["published"], ["corredor-mar-rojo"])

    def test_root_folder_doc_is_auto_classified_into_phase_subfolder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            cfg_path = _write_test_config(tmp_root)
            dossiers_dir = tmp_root / "contenido" / "dossiers"
            archive_dir = tmp_root / "archive"
            articles_json = tmp_root / "data" / "articles.json"

            gw = FakeDriveGateway(
                {
                    "folder_borradores": "borrador",
                    "folder_publicados": "publicado",
                    "folder_archivados": "archivado",
                }
            )
            gw.add_doc("doc_template", "_Plantilla Dossier — EJE GLOBAL", "folder_root", _sample_dossier_md())
            gw.add_doc(
                "doc_root_pub",
                "Corredor del Mar Rojo",
                "folder_root",
                _sample_dossier_md(status="publicado", slug="mar-rojo-raiz"),
            )

            rep = sync_from_drive(
                gateway=gw,
                config_path=cfg_path,
                dossiers_dir=dossiers_dir,
                archive_dir=archive_dir,
                root=tmp_root,
                articles_json=articles_json,
                render=False,
            )
            self.assertEqual(rep["errors"], [])
            self.assertEqual(rep["scanned_drive"], 1)
            self.assertEqual(gw.docs["doc_root_pub"]["folder_id"], "folder_publicados")
            self.assertEqual(rep["drive_moved"][0]["to_folder"], "Publicados")
            self.assertEqual(rep["site_sync"]["published"], ["mar-rojo-raiz"])


if __name__ == "__main__":
    unittest.main()
