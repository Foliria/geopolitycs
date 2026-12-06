#!/usr/bin/env python3
"""Prepara un paquete sanitizado de candidatos para procesar en Gemini (sin API Key)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global import ARCHIVE_DIR
from eje_global.ai.gemini_workspace import prepare_gemini_batch
from eje_global.archive.store import ArchiveStore
from scripts import update_news


def _collect_live_groups(max_groups: int) -> list[list[dict]]:
    """Usa la Etapa 1 RSS existente (sin publicar) para extraer grupos candidatos frescos."""
    store = ArchiveStore(ARCHIVE_DIR)
    existing = [
        {
            "slug": event.slug,
            "title": event.headline,
            "date": event.event_date,
            "source_url": next((s.url for s in event.sources if s.url), ""),
            "sources": [{"url": s.url} for s in event.sources if s.url],
        }
        for event in store.load_all_events()
    ]
    # Capturamos todos los ítems RSS mediante el mecanismo existente reutilizando la lista de feeds
    feed_items: list[dict] = []
    import urllib.error
    import urllib.request
    import xml.etree.ElementTree as ET
    from urllib.parse import urlparse

    for source_name, feed_url in update_news.RSS_FEEDS:
        try:
            req = urllib.request.Request(
                feed_url,
                headers={"User-Agent": "EjeGlobalBot/1.0 (+https://geopolitycs.com)"},
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                xml_bytes = resp.read(update_news.MAX_FEED_BYTES + 1)
            if len(xml_bytes) > update_news.MAX_FEED_BYTES:
                continue
            root_xml = ET.fromstring(xml_bytes)
        except (urllib.error.URLError, TimeoutError, OSError, ET.ParseError, ValueError):
            continue

        profile = update_news.FEED_PROFILES.get(source_name, {})
        for item in root_xml.findall(".//item"):
            title = update_news.strip_html(item.findtext("title", ""))
            desc = update_news.strip_html(item.findtext("description", ""))
            link = (item.findtext("link") or "").strip()
            parsed = urlparse(link)
            if not title or parsed.scheme not in {"http", "https"} or not parsed.netloc:
                continue
            combined = f"{title} {desc}"
            if not update_news.is_geopolitical(combined):
                continue
            pub_dt = update_news._parse_published_at(
                item.findtext("pubDate") or item.findtext("{http://purl.org/dc/elements/1.1/}date")
            )
            feed_items.append({
                "title": title,
                "description": desc,
                "link": link,
                "source_name": source_name,
                "published_at": update_news._datetime_string(pub_dt),
                "source_country": profile.get("country"),
                "source_region": profile.get("region"),
                "publisher_id": profile.get("publisher", update_news.slugify(source_name)),
                "source_type": profile.get("type", "medio-secundario"),
            })

    groups = update_news._group_feed_items(feed_items)
    # Filtrar duplicados ya archivados y priorizar grupos con más medios distintos
    fresh_groups = [
        g for g in groups
        if not any(
            update_news._same_story(item, prev)
            for item in g
            for prev in existing
        )
    ]
    fresh_groups.sort(key=lambda g: len({i["source_name"] for i in g}), reverse=True)
    return fresh_groups[:max_groups]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Genera un paquete sanitizado en borradores/ para análisis en Gemini sin API."
    )
    parser.add_argument(
        "--from-json",
        type=Path,
        default=None,
        help="Archivo JSON con lista de grupos candidatos (en lugar de descargar RSS en vivo).",
    )
    parser.add_argument(
        "--max-groups",
        type=int,
        default=10,
        help="Máximo de grupos candidatos a incluir en el lote (por defecto: 10).",
    )
    args = parser.parse_args()

    if args.from_json:
        groups = json.loads(args.from_json.read_text(encoding="utf-8"))
    else:
        groups = _collect_live_groups(args.max_groups)

    batch_path, instr_path = prepare_gemini_batch(groups)
    print(f"[OK] Paquete Gemini generado: {batch_path}")
    print(f"[OK] Instrucciones generadas: {instr_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
