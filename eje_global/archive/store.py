"""Almacén histórico acumulativo e inmutable basado en JSON particionado en Git."""

from __future__ import annotations

import json
import re
from pathlib import Path

from eje_global import ARCHIVE_DIR
from eje_global.schemas.models import (
    Actor,
    AITrace,
    AnalysisVersion,
    CorrectionLog,
    Dossier,
    EventRecord,
    StrategicInfrastructure,
)


def _date_partition(date_str: str) -> tuple[str, str]:
    match = re.match(r"^(\d{4})-(\d{2})", date_str or "")
    if match:
        return match.group(1), match.group(2)
    return "0000", "00"


class ArchiveStore:
    """Gestiona la lectura y escritura inmutable en archive/ sin truncamiento histórico."""

    def __init__(self, archive_dir: Path = ARCHIVE_DIR) -> None:
        self.archive_dir = Path(archive_dir)
        self.events_dir = self.archive_dir / "events"
        self.actors_dir = self.archive_dir / "actors"
        self.infrastructures_dir = self.archive_dir / "infrastructures"
        self.dossiers_dir = self.archive_dir / "dossiers"
        self.traces_dir = self.archive_dir / "traces"

    def ensure_dirs(self) -> None:
        for directory in (
            self.events_dir,
            self.actors_dir,
            self.infrastructures_dir,
            self.dossiers_dir,
            self.traces_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    def event_path(self, event: EventRecord) -> Path:
        year, month = _date_partition(event.event_date)
        return self.events_dir / year / month / f"{event.event_id}.json"

    def _find_event_path_by_id(self, event_id: str) -> Path | None:
        if not self.events_dir.exists():
            return None
        matches = list(self.events_dir.glob(f"*/*/{event_id}.json"))
        return matches[0] if matches else None

    def save_event(self, event: EventRecord, *, allow_migration_overwrite: bool = False) -> Path:
        """Guarda un EventRecord garantizando inmutabilidad de versiones previas y correcciones."""
        target = self.event_path(event)
        target.parent.mkdir(parents=True, exist_ok=True)

        existing_path = self._find_event_path_by_id(event.event_id)
        if existing_path and existing_path.is_file() and not allow_migration_overwrite:
            previous = EventRecord.model_validate_json(existing_path.read_text(encoding="utf-8"))
            if previous.slug != event.slug:
                raise ValueError(
                    f"El slug de un evento archivado es inmutable: {previous.slug} != {event.slug}"
                )
            prev_versions = {v.version_number: v for v in previous.analysis_versions}
            new_versions = {v.version_number: v for v in event.analysis_versions}
            for v_num, prev_v in prev_versions.items():
                if v_num not in new_versions:
                    raise ValueError(
                        f"No se permite eliminar la versión histórica v{v_num} de {event.event_id}."
                    )
                if new_versions[v_num].model_dump() != prev_v.model_dump():
                    raise ValueError(
                        f"No se permite sobrescribir la versión histórica v{v_num} de {event.event_id}; "
                        "cree una versión nueva."
                    )
            prev_correction_ids = {c.correction_id for c in previous.corrections}
            new_correction_ids = {c.correction_id for c in event.corrections}
            if not prev_correction_ids.issubset(new_correction_ids):
                raise ValueError(
                    f"No se permite eliminar entradas previas de corrections en {event.event_id}."
                )

        target.write_text(
            json.dumps(event.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return target

    def append_analysis_version(self, event_id: str, analysis: AnalysisVersion) -> EventRecord:
        event = self.load_event_by_id(event_id)
        if event is None:
            raise FileNotFoundError(f"Evento no encontrado en archive/: {event_id}")
        next_num = (max((v.version_number for v in event.analysis_versions), default=0)) + 1
        if analysis.version_number != next_num:
            raise ValueError(
                f"La nueva versión debe ser v{next_num}, no v{analysis.version_number}."
            )
        updated = event.model_copy(
            update={
                "analysis_versions": [*event.analysis_versions, analysis],
                "current_analysis_version": analysis.version_number,
                "updated_at": analysis.created_at,
            }
        )
        self.save_event(updated)
        return updated

    def append_correction(self, event_id: str, correction: CorrectionLog) -> EventRecord:
        event = self.load_event_by_id(event_id)
        if event is None:
            raise FileNotFoundError(f"Evento no encontrado en archive/: {event_id}")
        updated = event.model_copy(
            update={
                "corrections": [*event.corrections, correction],
                "updated_at": correction.date_utc,
            }
        )
        self.save_event(updated)
        return updated

    def load_event_by_id(self, event_id: str) -> EventRecord | None:
        path = self._find_event_path_by_id(event_id)
        if not path or not path.is_file():
            return None
        return EventRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def load_all_events(self) -> list[EventRecord]:
        if not self.events_dir.exists():
            return []
        events = [
            EventRecord.model_validate_json(path.read_text(encoding="utf-8"))
            for path in sorted(self.events_dir.glob("*/*/*.json"))
        ]
        # Orden editorial descendente: fecha más reciente primero, luego published_at, luego slug estable
        events.sort(
            key=lambda e: (e.event_date, e.published_at or "", e.slug),
            reverse=True,
        )
        return events

    def load_public_events(self) -> list[EventRecord]:
        """Devuelve únicamente los eventos visibles públicamente (excluye editorial_status='archived')."""
        return [e for e in self.load_all_events() if e.editorial_status != "archived"]

    def load_event_by_slug(self, slug: str) -> EventRecord | None:
        for event in self.load_all_events():
            if event.slug == slug:
                return event
        return None

    def save_actor(self, actor: Actor) -> Path:
        self.actors_dir.mkdir(parents=True, exist_ok=True)
        target = self.actors_dir / f"{actor.actor_id}.json"
        target.write_text(
            json.dumps(actor.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return target

    def load_all_actors(self) -> list[Actor]:
        if not self.actors_dir.exists():
            return []
        return [
            Actor.model_validate_json(path.read_text(encoding="utf-8"))
            for path in sorted(self.actors_dir.glob("*.json"))
        ]

    def save_infrastructure(self, infra: StrategicInfrastructure) -> Path:
        self.infrastructures_dir.mkdir(parents=True, exist_ok=True)
        target = self.infrastructures_dir / f"{infra.slug}.json"
        target.write_text(
            json.dumps(infra.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return target

    def load_all_infrastructures(self) -> list[StrategicInfrastructure]:
        if not self.infrastructures_dir.exists():
            return []
        return [
            StrategicInfrastructure.model_validate_json(path.read_text(encoding="utf-8"))
            for path in sorted(self.infrastructures_dir.glob("*.json"))
        ]

    def save_dossier(self, dossier: Dossier) -> Path:
        self.dossiers_dir.mkdir(parents=True, exist_ok=True)
        target = self.dossiers_dir / f"{dossier.slug}.json"
        target.write_text(
            json.dumps(dossier.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return target

    def load_all_dossiers(self) -> list[Dossier]:
        if not self.dossiers_dir.exists():
            return []
        return [
            Dossier.model_validate_json(path.read_text(encoding="utf-8"))
            for path in sorted(self.dossiers_dir.glob("*.json"))
        ]

    def save_trace(self, trace: AITrace) -> Path:
        year, month = _date_partition(trace.executed_at)
        target = self.traces_dir / f"{year}-{month}" / f"{trace.trace_id}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(trace.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return target

    def load_all_traces(self) -> list[AITrace]:
        if not self.traces_dir.exists():
            return []
        return [
            AITrace.model_validate_json(path.read_text(encoding="utf-8"))
            for path in sorted(self.traces_dir.glob("*/*.json"))
        ]
