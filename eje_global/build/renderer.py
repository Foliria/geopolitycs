"""Motor de renderizado estático Jinja2 alimentado desde ArchiveStore (archive/)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from eje_global import CONFIG_DIR, ROOT, SITE_URL, TEMPLATES_DIR
from eje_global.ai.language import detect_item_language, should_route_to_global
from eje_global.archive.store import ArchiveStore
from eje_global.build.version import resolve_build_version
from eje_global.images import resolve_render_image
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


def _event_language(event: EventRecord) -> str:
    if event.original_language and event.original_language.lower() != "es":
        return event.original_language.lower().split("-")[0]
    if event.route_to_global:
        return detect_item_language(event.headline, event.event_summary)
    return detect_item_language(event.headline, event.event_summary)


def _event_routed_to_global(event: EventRecord) -> bool:
    return event.is_routed_to_global() or should_route_to_global(_event_language(event))


class SiteRenderer:
    """Compila todas las vistas HTML estáticas de EJE GLOBAL usando plantillas Jinja2."""

    def __init__(
        self,
        root: Path = ROOT,
        templates_dir: Path = TEMPLATES_DIR,
        config_dir: Path = CONFIG_DIR,
        build_version: str | None = None,
    ) -> None:
        self.root = Path(root)
        self.env = Environment(
            loader=FileSystemLoader(str(templates_dir)),
            autoescape=select_autoescape(["html", "xml"]),
            keep_trailing_newline=True,
        )
        taxonomy = json.loads((Path(config_dir) / "taxonomy.json").read_text(encoding="utf-8"))
        self.regions: dict[str, dict[str, str]] = taxonomy["regions"]
        self.build_version = build_version or resolve_build_version(self.root)

    def _resolve_event_images(
        self,
        events: list[EventRecord],
        *,
        rel_root: str,
    ) -> dict[str, dict]:
        resolved: dict[str, dict] = {}
        for ev in events:
            if ev is None or ev.image is None:
                continue
            img = resolve_render_image(
                ev.image,
                root=self.root,
                rel_root=rel_root,
                build_version=self.build_version,
                fallback_alt=ev.headline,
            )
            if img is not None:
                resolved[ev.slug] = img
        return resolved

    def _base_context(
        self,
        *,
        page_title: str,
        page_description: str,
        rel_root: str,
        canonical_path: str,
        active_nav: str,
        og_type: str = "website",
        og_image: str | None = None,
        og_image_width: int | None = None,
        og_image_height: int | None = None,
        og_image_alt: str | None = None,
        json_ld: dict | None = None,
        utility_badge: str = "RADAR GLOBAL",
        ticker_text: str = "Seguimiento estratégico internacional · Archivo acumulativo y análisis multidimensional",
    ) -> dict:
        return {
            "site_url": SITE_URL,
            "page_title": page_title,
            "page_description": page_description,
            "rel_root": rel_root,
            "canonical_path": canonical_path,
            "active_nav": active_nav,
            "og_type": og_type,
            "og_image": og_image,
            "og_image_width": og_image_width,
            "og_image_height": og_image_height,
            "og_image_alt": og_image_alt,
            "json_ld": json.dumps(json_ld, ensure_ascii=False, indent=2) if json_ld else None,
            "today_label": _format_spanish_date(),
            "nav_items": NAV_ITEMS,
            "utility_badge": utility_badge,
            "ticker_text": ticker_text,
            "build_version": self.build_version,
        }

    def render_index(self, events: list[EventRecord]) -> Path:
        # La portada prioriza artículos en castellano; las notas no-españolas van exclusivamente a Agenda Global
        spanish_events = [e for e in events if not _event_routed_to_global(e)]
        lead = spanish_events[0] if spanish_events else None
        briefs = spanish_events[1:5]
        latest = spanish_events[5:11] or spanish_events[1:7]

        region_summaries = []
        for region_key, info in self.regions.items():
            if region_key == "global":
                r_events = [
                    e for e in events
                    if _event_routed_to_global(e) or e.primary_region == "global"
                ]
            else:
                r_events = [
                    e for e in events
                    if not _event_routed_to_global(e) and e.primary_region == region_key
                ]
            region_summaries.append({
                "key": region_key,
                "label": info["label"],
                "description": info["description"],
                "count": len(r_events),
                "latest_headline": r_events[0].headline if r_events else "",
            })

        json_ld = {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": "EJE GLOBAL",
            "url": f"{SITE_URL}/index.html",
            "description": "Observatorio de geopolítica y estrategia internacional: seguimiento informativo, contrastación documental, análisis histórico y perspectivas teóricas.",
        }
        visible_events = ([lead] if lead else []) + briefs + latest
        event_images = self._resolve_event_images(visible_events, rel_root="")
        ctx = self._base_context(
            page_title="EJE GLOBAL — Observatorio de Geopolítica y Estrategia Internacional",
            page_description="Observatorio editorial de geopolítica con cobertura diaria por regiones, corredores estratégicos, dossiers y archivo histórico.",
            rel_root="",
            canonical_path="index.html",
            active_nav="inicio",
            json_ld=json_ld,
            ticker_text=lead.headline if lead else "Seguimiento estratégico internacional en castellano",
        )
        ctx.update({
            "lead": lead,
            "briefs": briefs,
            "latest": latest,
            "event_images": event_images,
            "region_summaries": region_summaries,
            "total_public_events": len(events),
        })
        out = self.root / "index.html"
        out.write_text(self.env.get_template("index.html").render(**ctx), encoding="utf-8")
        return out

    def render_regions(self, events: list[EventRecord]) -> list[Path]:
        regions_dir = self.root / "regiones"
        regions_dir.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        template = self.env.get_template("region.html")

        for region_key, info in self.regions.items():
            if region_key == "global":
                # Agenda Global recibe notas globales en español + 100% de notas en otros idiomas.
                # Se ordena por fecha más reciente primero y, dentro del mismo día, se prioriza el castellano.
                region_events = [
                    e for e in events
                    if _event_routed_to_global(e) or e.primary_region == "global"
                ]
                region_events.sort(
                    key=lambda e: (
                        e.event_date,
                        1 if not _event_routed_to_global(e) else 0,
                        e.published_at or "",
                        e.slug,
                    ),
                    reverse=True,
                )
            else:
                region_events = [
                    e for e in events
                    if not _event_routed_to_global(e) and e.primary_region == region_key
                ]
            json_ld = {
                "@context": "https://schema.org",
                "@type": "CollectionPage",
                "name": info["title"],
                "description": info["description"],
                "url": f"{SITE_URL}/regiones/{region_key}.html",
            }
            event_languages = {e.slug: _event_language(e) for e in region_events}
            foreign_languages = sorted({lang for lang in event_languages.values() if lang != "es"})
            has_non_spanish = bool(foreign_languages)
            event_images = self._resolve_event_images(region_events, rel_root="../")
            ctx = self._base_context(
                page_title=f"{info['title']} | EJE GLOBAL",
                page_description=info["description"],
                rel_root="../",
                canonical_path=f"regiones/{region_key}.html",
                active_nav=region_key,
                json_ld=json_ld,
                ticker_text=f"{info['label']} · {len(region_events)} análisis en archivo",
            )
            ctx.update({
                "region_info": info,
                "region_events": region_events,
                "region_key": region_key,
                "event_languages": event_languages,
                "foreign_languages": foreign_languages,
                "has_non_spanish": has_non_spanish,
                "event_images": event_images,
            })
            target = regions_dir / f"{region_key}.html"
            target.write_text(template.render(**ctx), encoding="utf-8")
            written.append(target)
        return written

    def render_article(self, event: EventRecord, all_events: list[EventRecord]) -> Path:
        articles_dir = self.root / "articulos"
        articles_dir.mkdir(parents=True, exist_ok=True)
        related = [e for e in all_events if e.slug != event.slug and not _event_routed_to_global(e)][:3]
        citation_sources = [
            {"@type": "CreativeWork", "name": src.publisher_name, "url": src.url}
            for src in event.sources
            if src.url
        ]
        article_image = resolve_render_image(
            event.image,
            root=self.root,
            rel_root="../",
            build_version=self.build_version,
            fallback_alt=event.headline,
        )
        json_ld = {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "headline": event.headline,
            "description": event.event_summary,
            "image": article_image["abs_url"] if article_image else f"{SITE_URL}/og-image.png",
            "datePublished": event.event_date,
            "dateModified": event.updated_at,
            "author": {"@type": "Organization", "name": event.source_name or "EJE GLOBAL"},
            "publisher": {
                "@type": "Organization",
                "name": "EJE GLOBAL",
                "logo": {"@type": "ImageObject", "url": f"{SITE_URL}/assets/images/logo-192.png"},
            },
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
            og_image=article_image["abs_url"] if article_image else None,
            og_image_width=article_image["width"] if article_image else None,
            og_image_height=article_image["height"] if article_image else None,
            og_image_alt=article_image["alt"] if article_image else None,
            json_ld=json_ld,
        )
        ctx.update({
            "event": event,
            "article_image": article_image,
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
        event_images = self._resolve_event_images(dossier_events, rel_root="")
        ctx = self._base_context(
            page_title="Dossiers Estratégicos | EJE GLOBAL",
            page_description="Informes temáticos en profundidad sobre minerales críticos, cables submarinos y rutas del Ártico.",
            rel_root="",
            canonical_path="dossiers.html",
            active_nav="dossiers",
        )
        ctx["dossier_events"] = dossier_events
        ctx["event_images"] = event_images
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

    def render_404(self) -> Path:
        ctx = self._base_context(
            page_title="Página no encontrada (404) | EJE GLOBAL",
            page_description="La página solicitada no existe o fue archivada en EJE GLOBAL.",
            rel_root="/",
            canonical_path="404.html",
            active_nav="",
            utility_badge="ERROR 404",
            ticker_text="Recurso no encontrado · Navega a las secciones principales de EJE GLOBAL",
        )
        out = self.root / "404.html"
        out.write_text(self.env.get_template("404.html").render(**ctx), encoding="utf-8")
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

    def sync_article_navigation(self, events: list[EventRecord]) -> int:
        """Actualiza únicamente cabecera de marca, navegación, favicons y assets (?v=) en articulos/*.html existentes."""
        articles_dir = self.root / "articulos"
        if not articles_dir.exists():
            return 0
        ver = self.build_version
        nav_pattern = re.compile(
            r'<nav class="nav-bar" id="main-nav" aria-label="Secciones principales">.*?</nav>',
            re.DOTALL,
        )
        brand_pattern = re.compile(
            r'<a\s+href="\.\./index\.html(?:\?v=[^"]*)?"\s+class="brand">.*?</a>',
            re.DOTALL,
        )
        svg_favicon_pattern = re.compile(
            r'  <link rel="(?:alternate )?icon" type="image/svg\+xml" href="\.\./favicon\.svg(?:\?v=[^"]*)?"\s*/>'
        )
        preconnect_anchor = '  <link rel="preconnect" href="https://fonts.googleapis.com" />'
        favicon_block = (
            f'  <link rel="icon" type="image/png" sizes="192x192" href="../assets/images/logo-192.png?v={ver}" />\n'
            f'  <link rel="apple-touch-icon" href="../assets/images/logo-192.png?v={ver}" />\n'
            f'  <link rel="alternate icon" type="image/svg+xml" href="../favicon.svg?v={ver}" />'
        )
        new_brand = (
            f'<a href="../index.html?v={ver}" class="brand">\n'
            f'          <img\n'
            f'            src="../assets/images/logo.webp?v={ver}"\n'
            f'            alt="Logo de EJE GLOBAL — geopolitycs.com"\n'
            f'            class="brand-logo"\n'
            f'            width="56"\n'
            f'            height="56"\n'
            f'            decoding="async"\n'
            f'          />\n'
            f'          <span class="brand-text">\n'
            f'            <span class="brand-title">EJE GLOBAL</span>\n'
            f'            <span class="brand-sub">Observatorio de Geopolítica y Estrategia Internacional</span>\n'
            f'          </span>\n'
            f'        </a>'
        )
        href_patterns = [
            (re.compile(r'href="\.\./index\.html(?:\?v=[^"]*)?"'), f'href="../index.html?v={ver}"'),
            (re.compile(r'href="\.\./puntos-criticos\.html(?:\?v=[^"]*)?"'), f'href="../puntos-criticos.html?v={ver}"'),
            (re.compile(r'href="\.\./dossiers\.html(?:\?v=[^"]*)?"'), f'href="../dossiers.html?v={ver}"'),
            (re.compile(r'href="\.\./guia-editorial\.html(?:\?v=[^"#]*)?(#[^"]*)?"'), rf'href="../guia-editorial.html?v={ver}\1"'),
            (re.compile(r'href="\.\./styles\.css(?:\?v=[^"]*)?"'), f'href="../styles.css?v={ver}"'),
            (re.compile(r'href="\.\./favicon\.svg(?:\?v=[^"]*)?"'), f'href="../favicon.svg?v={ver}"'),
            (re.compile(r'href="\.\./assets/images/logo-192\.png(?:\?v=[^"]*)?"'), f'href="../assets/images/logo-192.png?v={ver}"'),
            (re.compile(r'src="\.\./assets/images/logo\.webp(?:\?v=[^"]*)?"'), f'src="../assets/images/logo.webp?v={ver}"'),
            (re.compile(r'src="\.\./app\.js(?:\?v=[^"]*)?"'), f'src="../app.js?v={ver}"'),
            (
                re.compile(r'src="\.\./assets/images/articles/([^"?#]+\.webp)(?:\?v=[^"]*)?"'),
                rf'src="../assets/images/articles/\1?v={ver}"',
            ),
            (
                re.compile(r'href="\.\./regiones/([a-z-]+)\.html(?:\?v=[^"]*)?"'),
                rf'href="../regiones/\1.html?v={ver}"',
            ),
        ]
        updated = 0
        for event in events:
            page_path = articles_dir / f"{event.slug}.html"
            if not page_path.is_file():
                continue
            original = page_path.read_text(encoding="utf-8")
            active_nav = "global" if _event_routed_to_global(event) else event.primary_region
            nav_links = "\n        ".join(
                f'<a href="../{href}?v={ver}" class="{"active" if key == active_nav else ""}">{label}</a>'
                for key, href, label in NAV_ITEMS
            )
            new_nav = (
                '<nav class="nav-bar" id="main-nav" aria-label="Secciones principales">\n        '
                f"{nav_links}\n      </nav>"
            )
            new_content = nav_pattern.sub(new_nav, original, count=1)
            new_content = brand_pattern.sub(new_brand, new_content, count=1)
            if "../assets/images/logo-192.png" not in new_content:
                if svg_favicon_pattern.search(new_content):
                    new_content = svg_favicon_pattern.sub(favicon_block, new_content, count=1)
                elif preconnect_anchor in new_content:
                    new_content = new_content.replace(
                        preconnect_anchor,
                        f"{favicon_block}\n{preconnect_anchor}",
                        1,
                    )
            for pattern, repl in href_patterns:
                new_content = pattern.sub(repl, new_content)
            if new_content != original:
                page_path.write_text(new_content, encoding="utf-8")
                updated += 1
        return updated

    def prune_archived_articles(self, archived_slugs: set[str]) -> int:
        """Elimina páginas HTML públicas de eventos archivados sin tocar sus registros en archive/."""
        articles_dir = self.root / "articulos"
        if not articles_dir.exists() or not archived_slugs:
            return 0
        removed = 0
        for slug in archived_slugs:
            page_path = articles_dir / f"{slug}.html"
            if page_path.is_file():
                page_path.unlink()
                removed += 1
        return removed

    def render_all(
        self,
        store: ArchiveStore,
        *,
        rebuild_articles: bool = False,
        refresh_slugs: set[str] | None = None,
        prune_archived: bool = True,
    ) -> dict[str, int]:
        all_events = store.load_all_events()
        events = [e for e in all_events if e.editorial_status != "archived"]
        archived_slugs = {e.slug for e in all_events if e.editorial_status == "archived"}

        pruned = self.prune_archived_articles(archived_slugs) if prune_archived else 0
        self.render_index(events)
        regions = self.render_regions(events)
        rendered_articles = self.render_articles(
            events,
            rebuild_existing=rebuild_articles,
            refresh_slugs=refresh_slugs,
        )
        synced_nav = self.sync_article_navigation(events)
        self.render_chokepoints()
        self.render_dossiers(events)
        self.render_editorial_guide()
        self.render_404()
        self.render_sitemap(events)
        return {
            "total_events": len(events),
            "archived_events": len(archived_slugs),
            "archived_pruned": pruned,
            "regions_rendered": len(regions),
            "articles_rendered": rendered_articles,
            "articles_nav_synced": synced_nav,
            "build_version": self.build_version,
        }
