"""Índice relacional SQLite 3 + FTS5 reconstruible determinísticamente desde archive/."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from eje_global import BUILD_DIR
from eje_global.archive.store import ArchiveStore

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    schema_version INTEGER NOT NULL,
    editorial_status TEXT NOT NULL,
    headline TEXT NOT NULL,
    event_summary TEXT NOT NULL,
    informative_summary TEXT NOT NULL,
    event_date TEXT NOT NULL,
    captured_at TEXT,
    published_at TEXT,
    updated_at TEXT NOT NULL,
    primary_region TEXT NOT NULL,
    region_label TEXT NOT NULL,
    relevance_level TEXT,
    corroboration_level TEXT NOT NULL,
    triangulation_level TEXT,
    current_analysis_version INTEGER NOT NULL,
    is_dossier INTEGER NOT NULL DEFAULT 0,
    countries_json TEXT NOT NULL,
    sectors_json TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    actors_json TEXT NOT NULL,
    original_language TEXT NOT NULL DEFAULT 'es',
    route_to_global INTEGER NOT NULL DEFAULT 0,
    original_headline TEXT,
    original_summary TEXT
);

CREATE TABLE IF NOT EXISTS source_documents (
    source_id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    publisher_id TEXT NOT NULL,
    publisher_name TEXT NOT NULL,
    source_country TEXT,
    source_region TEXT,
    language TEXT NOT NULL,
    source_tier TEXT NOT NULL,
    shared_agency TEXT NOT NULL,
    origin_key TEXT NOT NULL,
    original_title TEXT NOT NULL,
    published_at TEXT,
    captured_at TEXT,
    http_status INTEGER
);

CREATE TABLE IF NOT EXISTS event_sources (
    event_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    role TEXT NOT NULL,
    independent_verified_by_human INTEGER NOT NULL DEFAULT 0,
    corroboration_notes TEXT NOT NULL,
    PRIMARY KEY (event_id, source_id),
    FOREIGN KEY (event_id) REFERENCES events(event_id) ON DELETE CASCADE,
    FOREIGN KEY (source_id) REFERENCES source_documents(source_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS claims (
    event_id TEXT NOT NULL,
    claim_id TEXT NOT NULL,
    text TEXT NOT NULL,
    epistemic_status TEXT NOT NULL,
    supporting_source_ids_json TEXT NOT NULL,
    contradicting_source_ids_json TEXT NOT NULL,
    attribution TEXT NOT NULL,
    PRIMARY KEY (event_id, claim_id),
    FOREIGN KEY (event_id) REFERENCES events(event_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS analysis_versions (
    analysis_version_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL,
    validation_status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    UNIQUE (event_id, version_number),
    FOREIGN KEY (event_id) REFERENCES events(event_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS actors (
    actor_id TEXT PRIMARY KEY,
    canonical_name TEXT NOT NULL,
    actor_type TEXT NOT NULL,
    iso_code TEXT,
    region TEXT,
    aliases_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS actor_relations (
    relation_id TEXT PRIMARY KEY,
    source_actor_id TEXT NOT NULL,
    target_actor_id TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    epistemic_status TEXT NOT NULL,
    event_id TEXT,
    evidence_source_ids_json TEXT NOT NULL,
    rationale TEXT NOT NULL,
    FOREIGN KEY (event_id) REFERENCES events(event_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS event_relations (
    source_event_id TEXT NOT NULL,
    target_event_id TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    rationale TEXT NOT NULL,
    PRIMARY KEY (source_event_id, target_event_id, relation_type),
    FOREIGN KEY (source_event_id) REFERENCES events(event_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS strategic_infrastructures (
    infrastructure_id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    region TEXT NOT NULL,
    summary TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dossiers (
    dossier_id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    region TEXT NOT NULL,
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dossier_events (
    dossier_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    PRIMARY KEY (dossier_id, event_id),
    FOREIGN KEY (dossier_id) REFERENCES dossiers(dossier_id) ON DELETE CASCADE,
    FOREIGN KEY (event_id) REFERENCES events(event_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS corrections_log (
    correction_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    date_utc TEXT NOT NULL,
    correction_type TEXT NOT NULL,
    field_changed TEXT NOT NULL,
    reason TEXT NOT NULL,
    author TEXT NOT NULL,
    FOREIGN KEY (event_id) REFERENCES events(event_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS ai_traces (
    trace_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    event_id TEXT,
    stage TEXT NOT NULL,
    model_provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    prompt_name TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    prompt_sha256 TEXT NOT NULL,
    executed_at TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    estimated_cost_usd REAL NOT NULL,
    validation_outcome TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(
    event_id UNINDEXED,
    slug UNINDEXED,
    headline,
    summary,
    body_text,
    actors,
    tags,
    region_label
);

CREATE INDEX IF NOT EXISTS idx_events_date ON events(event_date DESC);
CREATE INDEX IF NOT EXISTS idx_events_region ON events(primary_region, event_date DESC);
CREATE INDEX IF NOT EXISTS idx_events_status ON events(editorial_status);
CREATE INDEX IF NOT EXISTS idx_events_lang_global ON events(original_language, route_to_global);
CREATE INDEX IF NOT EXISTS idx_relations_event ON actor_relations(event_id);
"""

ADDITIVE_EVENT_COLUMNS: tuple[tuple[str, str], ...] = (
    ("original_language", "TEXT NOT NULL DEFAULT 'es'"),
    ("route_to_global", "INTEGER NOT NULL DEFAULT 0"),
    ("original_headline", "TEXT"),
    ("original_summary", "TEXT"),
)


def migrate_sqlite_schema(db_path: Path) -> list[str]:
    """Aplica migración aditiva (ALTER TABLE) sin pérdida de datos sobre bases SQLite existentes."""
    added: list[str] = []
    with sqlite3.connect(db_path) as conn:
        existing = {row[1] for row in conn.execute("PRAGMA table_info(events)").fetchall()}
        if not existing:
            return added
        for col_name, col_def in ADDITIVE_EVENT_COLUMNS:
            if col_name not in existing:
                conn.execute(f"ALTER TABLE events ADD COLUMN {col_name} {col_def}")
                added.append(col_name)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_events_lang_global "
            "ON events(original_language, route_to_global)"
        )
    return added


class SQLiteArchiveIndex:
    """Motor SQLite + FTS5 compilado desde archive/ para consultas rápidas e integridad referencial."""

    def __init__(self, db_path: Path = BUILD_DIR / "observatorio.sqlite") -> None:
        self.db_path = Path(db_path)

    def rebuild_from_store(self, store: ArchiveStore) -> dict[str, int]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if self.db_path.exists():
            self.db_path.unlink()

        events = store.load_all_events()
        actors = store.load_all_actors()
        infras = store.load_all_infrastructures()
        dossiers = store.load_all_dossiers()
        traces = store.load_all_traces()

        with sqlite3.connect(self.db_path) as conn:
            conn.executescript(SCHEMA_SQL)
            conn.execute("PRAGMA foreign_keys = ON;")

            for actor in actors:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO actors
                    (actor_id, canonical_name, actor_type, iso_code, region, aliases_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        actor.actor_id,
                        actor.canonical_name,
                        actor.actor_type,
                        actor.iso_code,
                        actor.region,
                        json.dumps(actor.aliases, ensure_ascii=False),
                    ),
                )

            for infra in infras:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO strategic_infrastructures
                    (infrastructure_id, slug, name, category, region, summary)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        infra.infrastructure_id,
                        infra.slug,
                        infra.name,
                        infra.category,
                        infra.region,
                        infra.summary,
                    ),
                )

            for dossier in dossiers:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO dossiers
                    (dossier_id, slug, title, region, status, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        dossier.dossier_id,
                        dossier.slug,
                        dossier.title,
                        dossier.region,
                        dossier.status,
                        dossier.updated_at,
                    ),
                )

            indexed_event_ids: set[str] = set()
            for event in events:
                indexed_event_ids.add(event.event_id)
                conn.execute(
                    """
                    INSERT INTO events (
                        event_id, slug, schema_version, editorial_status, headline,
                        event_summary, informative_summary, event_date, captured_at,
                        published_at, updated_at, primary_region, region_label,
                        relevance_level, corroboration_level, triangulation_level,
                        current_analysis_version, is_dossier, countries_json,
                        sectors_json, tags_json, actors_json,
                        original_language, route_to_global, original_headline, original_summary
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.event_id,
                        event.slug,
                        event.schema_version,
                        event.editorial_status,
                        event.headline,
                        event.event_summary,
                        event.informative_summary,
                        event.event_date,
                        event.captured_at,
                        event.published_at,
                        event.updated_at,
                        event.primary_region,
                        event.region_label,
                        event.relevance_level,
                        event.corroboration_level,
                        event.triangulation_level,
                        event.current_analysis_version,
                        1 if event.is_dossier else 0,
                        json.dumps(event.countries, ensure_ascii=False),
                        json.dumps(event.strategic_sectors, ensure_ascii=False),
                        json.dumps(event.tags, ensure_ascii=False),
                        json.dumps(event.actor_names, ensure_ascii=False),
                        event.original_language,
                        1 if event.is_routed_to_global() else 0,
                        event.original_headline,
                        event.original_summary,
                    ),
                )

                source_role_map = {es.source_id: es for es in event.event_sources}
                for src in event.sources:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO source_documents (
                            source_id, url, publisher_id, publisher_name, source_country,
                            source_region, language, source_tier, shared_agency, origin_key,
                            original_title, published_at, captured_at, http_status
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            src.source_id,
                            src.url,
                            src.publisher_id,
                            src.publisher_name,
                            src.source_country,
                            src.source_region,
                            src.language,
                            src.source_tier,
                            src.shared_agency,
                            src.origin_key,
                            src.original_title,
                            src.published_at,
                            src.captured_at,
                            src.http_status,
                        ),
                    )
                    es = source_role_map.get(src.source_id)
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO event_sources
                        (event_id, source_id, role, independent_verified_by_human, corroboration_notes)
                        VALUES (?, ?, ?, ?, ?)
                        """,
                        (
                            event.event_id,
                            src.source_id,
                            es.role if es else "referencia",
                            1 if (es and es.independent_verified_by_human) else 0,
                            es.corroboration_notes if es else "",
                        ),
                    )

                for claim in event.claims:
                    conn.execute(
                        """
                        INSERT INTO claims (
                            event_id, claim_id, text, epistemic_status,
                            supporting_source_ids_json, contradicting_source_ids_json, attribution
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            event.event_id,
                            claim.claim_id,
                            claim.text,
                            claim.epistemic_status,
                            json.dumps(claim.supporting_source_ids, ensure_ascii=False),
                            json.dumps(claim.contradicting_source_ids, ensure_ascii=False),
                            claim.attribution,
                        ),
                    )

                for version in event.analysis_versions:
                    conn.execute(
                        """
                        INSERT INTO analysis_versions (
                            analysis_version_id, event_id, version_number, created_at,
                            created_by, validation_status, payload_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            version.analysis_version_id,
                            event.event_id,
                            version.version_number,
                            version.created_at,
                            version.created_by,
                            version.validation_report.status,
                            json.dumps(version.model_dump(mode="json"), ensure_ascii=False),
                        ),
                    )

                for rel in event.actor_relations:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO actor_relations (
                            relation_id, source_actor_id, target_actor_id, relation_type,
                            epistemic_status, event_id, evidence_source_ids_json, rationale
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            rel.relation_id,
                            rel.source_actor_id,
                            rel.target_actor_id,
                            rel.relation_type,
                            rel.epistemic_status,
                            event.event_id,
                            json.dumps(rel.evidence_source_ids, ensure_ascii=False),
                            rel.rationale,
                        ),
                    )

                for ev_rel in event.related_events:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO event_relations
                        (source_event_id, target_event_id, relation_type, rationale)
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            event.event_id,
                            ev_rel.target_event_id,
                            ev_rel.relation_type,
                            ev_rel.rationale,
                        ),
                    )

                for corr in event.corrections:
                    conn.execute(
                        """
                        INSERT INTO corrections_log
                        (correction_id, event_id, date_utc, correction_type, field_changed, reason, author)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            corr.correction_id,
                            event.event_id,
                            corr.date_utc,
                            corr.correction_type,
                            corr.field_changed,
                            corr.reason,
                            corr.author,
                        ),
                    )

                body_text = " ".join(event.body)
                if event.claims:
                    body_text = f"{body_text} " + " ".join(c.text for c in event.claims)
                conn.execute(
                    """
                    INSERT INTO events_fts
                    (event_id, slug, headline, summary, body_text, actors, tags, region_label)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        event.event_id,
                        event.slug,
                        event.headline,
                        f"{event.event_summary} {event.informative_summary}".strip(),
                        body_text.strip(),
                        " ".join(event.actor_names),
                        " ".join(event.tags + event.strategic_sectors),
                        event.region_label,
                    ),
                )

            for dossier in dossiers:
                for ev_id in dossier.event_ids:
                    if ev_id in indexed_event_ids:
                        conn.execute(
                            "INSERT OR IGNORE INTO dossier_events (dossier_id, event_id) VALUES (?, ?)",
                            (dossier.dossier_id, ev_id),
                        )

            for trace in traces:
                conn.execute(
                    """
                    INSERT INTO ai_traces (
                        trace_id, run_id, event_id, stage, model_provider, model_id,
                        prompt_name, prompt_version, prompt_sha256, executed_at,
                        input_tokens, output_tokens, estimated_cost_usd, validation_outcome
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        trace.trace_id,
                        trace.run_id,
                        trace.event_id,
                        trace.stage,
                        trace.model_provider,
                        trace.model_id,
                        trace.prompt_name,
                        trace.prompt_version,
                        trace.prompt_sha256,
                        trace.executed_at,
                        trace.input_tokens,
                        trace.output_tokens,
                        trace.estimated_cost_usd,
                        trace.validation_outcome,
                    ),
                )

            fk_errors = conn.execute("PRAGMA foreign_key_check;").fetchall()
            if fk_errors:
                raise RuntimeError(f"Error de integridad referencial en SQLite: {fk_errors}")

        return {
            "events": len(events),
            "actors": len(actors),
            "infrastructures": len(infras),
            "dossiers": len(dossiers),
            "traces": len(traces),
        }

    def search_events(
        self,
        query: str,
        limit: int = 10,
        *,
        include_archived: bool = False,
    ) -> list[dict]:
        """Búsqueda de texto completo sobre el archivo histórico vía SQLite FTS5."""
        if not query.strip() or not self.db_path.is_file():
            return []
        safe_tokens = [token.replace('"', "") for token in query.split() if token.strip()]
        if not safe_tokens:
            return []
        fts_query = " OR ".join(f'"{token}"' for token in safe_tokens)
        archived_clause = "" if include_archived else "AND e.editorial_status != 'archived'"
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                f"""
                SELECT e.event_id, e.slug, e.headline, e.event_date, e.primary_region,
                       e.region_label, e.editorial_status, bm25(events_fts) AS rank
                FROM events_fts
                JOIN events e ON e.event_id = events_fts.event_id
                WHERE events_fts MATCH ? {archived_clause}
                ORDER BY rank ASC, e.event_date DESC
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_stats(self) -> dict[str, int]:
        with sqlite3.connect(self.db_path) as conn:
            return {
                table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in (
                    "events",
                    "source_documents",
                    "claims",
                    "analysis_versions",
                    "actors",
                    "actor_relations",
                    "strategic_infrastructures",
                    "dossiers",
                    "corrections_log",
                    "ai_traces",
                )
            }
