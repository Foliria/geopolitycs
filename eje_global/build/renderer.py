"""Motor de renderizado estático Jinja2 alimentado desde ArchiveStore (archive/)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from eje_global import CONFIG_DIR, ROOT, SITE_URL, TEMPLATES_DIR
from eje_global.archive.store import ArchiveStore
from eje_global.schemas.models import EventRecord

SPANISH_MONTHS = {
    1: "ENE", 2: "FEB", 3: "MAR", 4: "ABR", 5: "MAY", 6: "JUN",
    7: "JUL", 8: "AGO", 9: "SEP", 10: "OCT", 11: "NOV", 12: "DIC",
}

NAV_ITEMS = (
    ("inicio", "index.html", "Portada"),
    ("norteamerica", "regiones/norteamerica.html", "Norteamérica"),
    ("indo-pacifico", "regiones/indo-pacifico.html", "Indo-Pacífico"),
    ("europa-eurasia", "regiones/europa-eurasia.html", "Europa y Eurasia"),
    ("america-latina", "regiones/america-latina.html", "América Latina"),
    ("oriente-medio", "regiones/oriente-medio.html", "Oriente Medio"),
    ("africa", "regiones/africa.html", "África"),
    ("global", "regiones/global.html", "Agenda global"),
    ("puntos-criticos", "puntos-criticos.html", "Puntos Críticos"),
    ("dossiers", "dossiers.html", "Dossiers"),
)

THEORY_LABELS = (
    ("realismo_politico", "Realismo Político"),
    ("economia_politica_internacional", "Economía Política Internacional"),
    ("constructivismo", "Constructivismo"),
    ("teoria_critica", "Teoría Crítica"),
)


def _format_spanish_date(dt: datetime | None = None) -> str:
    now = dt or datetime.now(timezone.utc)
    return f"{now.day:02d} {SPANISH_MONTHS[now.month]} {now.year}"


class SiteRenderer:
    """Compila todas las vistas HTML estáticas de EJE GLOBAL usando plantillas Jinja2."""

    def __init__(
        self,
        root: Path = ROOT,
        templates_dir: Path = TEMPLATES_DIR,
        config_dir: Path = CONFIG_DIR,
    ) -> None:
        self.root = Path(root)
        self.env = Environment(
            loader=FileSystemLoader(str(templates_dir)),
            autoescape=select_autoescape(["html", "xml"]),
            keep_trailing_newline=True,
        )
        taxonomy = json.loads((Path(config_dir) / "taxonomy.json").read_text(encoding="utf-8"))
        self.regions: dict[str, dict[str, str]] = taxonomy["regions"]

    def _base_context(
        self,
        *,
        page_title: str,
        page_description: str,
        rel_root: str,
        canonical_path: str,
        active_nav: str,
        og_type: str = "website",
        json_ld: dict | None = None,
        utility_badge: str = "RADAR GLOBAL",
    ) -> dict:
        return {
            "site_url": SITE_URL,
            "page_title": page_title,
            "page_description": page_description,
            "rel_root": rel_root,
            "canonical_path": canonical_path,
            "active_nav": active_nav,
            "og_type": og_type,
            "json_ld": json.dumps(json_ld, ensure_ascii=False, indent=2) if json_ld else None,
            "today_label": _format_spanish_date(),
            "nav_items": NAV_ITEMS,
            "utility_badge": utility_badge,
        }

    def render_index(self, events: list[EventRecord]) -> Path:
        lead = events[0] if events else None
        briefs = events[1:5]
        latest = events[5:11] or events[1:7]
        json_ld = {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": "EJE GLOBAL",
            "url": f"{SITE_URL}/index.html",
            "description": "Observatorio de geopolítica y estrategia internacional: seguimiento informativo, contrastación documental, análisis histórico y perspectivas teóricas.",
        }
        ctx = self._base_context(
            page_title="EJE GLOBAL — Observatorio de Geopolítica y Estrategia Internacional",
            page_description="Observatorio editorial de geopolítica con cobertura diaria por regiones, corredores estratégicos, dossiers y archivo histórico.",
            rel_root="",
            canonical_path="index.html",
            active_nav="inicio",
            json_ld=json_ld,
        )
        ctx.update({"lead": lead, "briefs": briefs, "latest": latest})
        out = self.root / "index.html"
        out.write_text(self.env.get_template("index.html").render(**ctx), encoding="utf-8")
        return out

    def render_regions(self, events: list[EventRecord]) -> list[Path]:
        regions_dir = self.root / "regiones"
        regions_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        template = self.env.get_template("region.html")

        for region_key, info in self.regions.items():
            region_events = [
                e for e in events
                if e.primary_region == region_key or region_key in e.regions
            ]
            json_ld = {
                "@context": "https://schema.org",
                "@type": "CollectionPage",
                "name": info["title"],
                "description": info["description"],
                "url": f"{SITE_URL}/regiones/{region_key}.html",
            }
            ctx = self._base_context(
                page_title=f"{info['title']} | EJE GLOBAL",
                page_description=info["description"],
                rel_root="../",
                canonical_path=f"regiones/{region_key}.html",
                active_nav=region_key,
                json_ld=json_ld,
            )
            ctx.update({"region_info": info, "region_events": region_events})
            target = regions_dir / f"{region_key}.html"
            target.write_text(template.render(**ctx), encoding="utf-8")
            written.append(target)
        return written

    def render_article(self, event: EventRecord, all_events: list[EventRecord]) -> Path:
        articles_dir = self.root / "articulos"
        articles_dir.mkdir(parents=True, exist_ok=True)
        related = [e for e in all_events if e.slug != event.slug][:3]
        citation_sources = [
            {"@type": "CreativeWork", "name": src.publisher_name, "url": src.url}
            for src in event.sources
            if src.url
        ]
        json_ld = {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "headline": event.headline,
            "description": event.event_summary,
            "datePublished": event.event_date,
            "dateModified": event.updated_at,
            "author": {"@type": "Organization", "name": event.source_name or "EJE GLOBAL"},
            "publisher": {"@type": "Organization", "name": "EJE GLOBAL"},
            "mainEntityOfPage": f"{SITE_URL}/articulos/{event.slug}.html",
            "citation": citation_sources,
            "isBasedOn": [src.url for src in event.sources if src.url],
        }
        ctx = self._base_context(
            page_title=f"{event.headline} | EJE GLOBAL",
            page_description=event.event_summary or event.headline,
            rel_root="../",
            canonical_path=f"articulos/{event.slug}.html",
            active_nav=event.primary_region,
            og_type="article",
            json_ld=json_ld,
        )
        ctx.update({
            "event": event,
            "analysis": event.current_analysis(),
            "related": related,
            "theory_labels": THEORY_LABELS,
        })
        target = articles_dir / f"{event.slug}.html"
        target.write_text(self.env.get_template("article.html").render(**ctx), encoding="utf-8")
        return target

    def render_articles(
        self,
        events: list[EventRecord],
        *,
        rebuild_existing: bool = False,
        refresh_slugs: set[str] | None = None,
    ) -> int:
        refresh_slugs = refresh_slugs or set()
        rendered = 0
        articles_dir = self.root / "articulos"
        for event in events:
            page_path = articles_dir / f"{event.slug}.html"
            if page_path.exists() and not rebuild_existing and event.slug not in refresh_slugs:
                continue
            self.render_article(event, events)
            rendered += 1
        return rendered

    def render_chokepoints(self) -> Path:
        ctx = self._base_context(
            page_title="Puntos Críticos del Comercio y la Energía | EJE GLOBAL",
            page_description="Análisis interactivo de los principales estrechos y canales marítimos: Malaca, Ormuz, Suez y Panamá.",
            rel_root="",
            canonical_path="puntos-criticos.html",
            active_nav="puntos-criticos",
        )
        out = self.root / "puntos-criticos.html"
        out.write_text(self.env.get_template("puntos_criticos.html").render(**ctx), encoding="utf-8")
        return out

    def render_dossiers(self, events: list[EventRecord]) -> Path:
        dossier_events = [e for e in events if e.is_dossier]
        ctx = self._base_context(
            page_title="Dossiers Estratégicos | EJE GLOBAL",
            page_description="Informes temáticos en profundidad sobre minerales críticos, cables submarinos y rutas del Ártico.",
            rel_root="",
            canonical_path="dossiers.html",
            active_nav="dossiers",
        )
        ctx["dossier_events"] = dossier_events
        out = self.root / "dossiers.html"
        out.write_text(self.env.get_template("dossiers.html").render(**ctx), encoding="utf-8")
        return out

    def render_editorial_guide(self) -> Path:
        json_ld = {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "AboutPage",
                    "@id": f"{SITE_URL}/guia-editorial.html#page",
                    "url": f"{SITE_URL}/guia-editorial.html",
                    "name": "Guía editorial y política de correcciones | EJE GLOBAL",
                    "description": "Alcance, criterios editoriales, fuentes, cuatro perspectivas teóricas y política de correcciones de EJE GLOBAL.",
                    "isPartOf": {"@type": "WebSite", "name": "EJE GLOBAL", "url": f"{SITE_URL}/"},
                    "about": ["Geopolítica", "Relaciones internacionales", "Observatorio estratégico"],
                },
                {
                    "@type": "BreadcrumbList",
                    "itemListElement": [
                        {"@type": "ListItem", "position": 1, "name": "Portada", "item": f"{SITE_URL}/index.html"},
                        {"@type": "ListItem", "position": 2, "name": "Guía editorial", "item": f"{SITE_URL}/guia-editorial.html"},
                    ],
                },
            ],
        }
        ctx = self._base_context(
            page_title="Guía editorial y política de correcciones | EJE GLOBAL",
            page_description="Conoce el alcance, los criterios de selección, las fuentes, las cuatro perspectivas teóricas y el proceso de correcciones de EJE GLOBAL.",
            rel_root="",
            canonical_path="guia-editorial.html",
            active_nav="guia-editorial",
            json_ld=json_ld,
            utility_badge="MÉTODO EDITORIAL",
        )
        out = self.root / "guia-editorial.html"
        out.write_text(self.env.get_template("guia_editorial.html").render(**ctx), encoding="utf-8")
        return out

    def render_sitemap(self, events: list[EventRecord]) -> Path:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        urls = [
            ("index.html", today, "1.0"),
            ("puntos-criticos.html", today, "0.8"),
            ("dossiers.html", today, "0.8"),
            ("guia-editorial.html", today, "0.8"),
        ]
        for region_key in self.regions:
            urls.append((f"regiones/{region_key}.html", today, "0.8"))
        for event in events:
            urls.append((f"articulos/{event.slug}.html", event.event_date, "0.9"))

        entries = "\n".join(
            f"  <url>\n    <loc>{SITE_URL}/{path}</loc>\n    <lastmod>{lastmod}</lastmod>\n    <priority>{prio}</priority>\n  </url>"
            for path, lastmod, prio in urls
        )
        xml = f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{entries}\n</urlset>\n'
        out = self.root / "sitemap.xml"
        out.write_text(xml, encoding="utf-8")
        return out

    def render_all(
        self,
        store: ArchiveStore,
        *,
        rebuild_articles: bool = False,
        refresh_slugs: set[str] | None = None,
    ) -> dict[str, int]:
        events = store.load_all_events()
        self.render_index(events)
        regions = self.render_regions(events)
        rendered_articles = self.render_articles(
            events,
            rebuild_existing=rebuild_articles,
            refresh_slugs=refresh_slugs,
        )
        self.render_chokepoints()
        self.render_dossiers(events)
        self.render_editorial_guide()
        self.render_sitemap(events)
        return {
            "total_events": len(events),
            "regions_rendered": len(regions),
            "articles_rendered": rendered_articles,
        }
