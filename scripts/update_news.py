#!/usr/bin/env python3
"""
EJE GLOBAL — Generador multipágina SEO + Actualizador diario de noticias RSS.
Uso:
  python scripts/update_news.py              # Descarga noticias RSS y reconstruye el sitio
  python scripts/update_news.py --build-only # Solo reconstruye las páginas HTML desde data/articles.json
  python scripts/update_news.py --refresh-analysis # Actualiza el análisis de artículos ya publicados
"""

from __future__ import annotations

import argparse
import html
import json
import re
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "articles.json"
ARTICLES_DIR = ROOT / "articulos"
REGIONS_DIR = ROOT / "regiones"

SITE_URL = "https://geopolitycs.com"

REGIONS = {
    "norteamerica": {
        "label": "Norteamérica",
        "title": "Norteamérica — Estrategia, Comercio, Tecnología y Defensa",
        "description": "Análisis geopolítico de Estados Unidos y Canadá: política comercial, IA, energía, seguridad hemisférica y el Ártico.",
    },
    "indo-pacifico": {
        "label": "Indo-Pacífico",
        "title": "Indo-Pacífico — Geopolítica, Semiconductores y Rutas Marítimas",
        "description": "Análisis sobre el Estrecho de Malaca, China, Taiwán, Japón, India, ASEAN y cadenas tecnológicas en el Indo-Pacífico.",
    },
    "europa-eurasia": {
        "label": "Europa y Eurasia",
        "title": "Europa y Eurasia — Seguridad, Energía y Corredores Continentales",
        "description": "Cobertura estratégica sobre la Unión Europea, OTAN, Ucrania, el Cáucaso, Asia Central y el Ártico.",
    },
    "america-latina": {
        "label": "América Latina",
        "title": "América Latina — Minerales Críticos, Comercio y Diplomacia",
        "description": "Análisis geopolítico de América Latina: litio, Canal de Panamá, integración regional y relaciones con grandes potencias.",
    },
    "oriente-medio": {
        "label": "Oriente Medio",
        "title": "Oriente Medio — Energía, Mar Rojo y Equilibrio Regional",
        "description": "Seguimiento estratégico del Golfo Pérsico, Estrecho de Ormuz, Mar Rojo, Bab el-Mandeb y diplomacia regional.",
    },
}

RSS_FEEDS = [
    ("BBC Mundo", "https://feeds.bbci.co.uk/mundo/internacional/rss.xml"),
    ("DW Español", "https://rss.dw.com/xml/rss-sp-all"),
    ("France 24 Español", "https://www.france24.com/es/rss"),
    ("ONU Noticias", "https://news.un.org/feed/subscribe/es/news/all/rss.xml"),
    ("EL PAÍS Internacional", "https://feeds.elpais.com/mrss-s/pages/ep/site/elpais.com/section/internacional/portada"),
    ("ABC Internacional", "https://www.abc.es/rss/feeds/abc_Internacional.xml"),
]

MATCH_STOP_WORDS = {
    "acerca", "ademas", "ahora", "algunos", "ante", "cada", "como", "con", "contra",
    "cuando", "desde", "donde", "durante", "entre", "esta", "este", "estos", "hacia",
    "hasta", "luego", "mientras", "mismo", "mundo", "nueva", "nuevo", "otros", "para",
    "pero", "porque", "puede", "que", "quien", "sobre", "tambien", "tras", "una", "uno",
    "unos", "unas", "segun", "the", "and", "for", "from", "with", "that", "this", "after",
    "over", "into", "its", "their", "they", "will", "has", "have", "was", "were",
}

ANALYSIS_LENSES = [
    (
        ("disuasion nuclear", "paraguas nuclear", "arsenal nuclear", "armas nucleares"),
        "Los cambios en los compromisos de disuasión pueden redefinir las garantías de seguridad entre aliados y el equilibrio estratégico europeo; habrá que comprobar qué compromisos concretos se acuerdan.",
    ),
    (
        ("conflicto armado", "guerra", "invasion", "ataque militar", "misil", "ocupado", "tropas"),
        "El episodio puede modificar el control territorial, las capacidades o los cálculos de seguridad de los actores implicados; el alcance depende de hechos confirmados y de sus respuestas, no solo de las declaraciones iniciales.",
    ),
    (
        (
            "militar", "ataque", "guerra", "defensa", "otan", "misil", "armada",
            "ejercicios", "maniobras", "frontera", "seguridad", "patrulla",
            "avion de combate", "cazas", "aguas disputadas", "provocacion",
        ),
        "Si se confirma y se mantiene, puede alterar cálculos de seguridad y las posiciones de los actores implicados; habrá que observar sus respuestas y cualquier cambio operativo.",
    ),
    (
        ("energia", "petroleo", "gas", "nuclear", "electricidad", "oleoducto", "ormuz"),
        "Su impacto dependerá de cómo afecte el suministro, las rutas de tránsito o los precios; cambios persistentes podrían modificar dependencias y capacidad de negociación.",
    ),
    (
        ("arancel", "comercio", "export", "import", "sancion", "inversion", "mercado", "moneda", "deuda"),
        "La dimensión económica puede repercutir en cadenas de suministro y convertirse en una herramienta de negociación; conviene seguir las medidas concretas y las respuestas de los socios.",
    ),
    (
        ("tecnologia", "inteligencia artificial", "semiconductor", "chip", "datos", "ciber", "telecomunic"),
        "El control de tecnología o infraestructura crítica puede afectar la autonomía estratégica y las dependencias entre países; el alcance dependerá de las medidas que se adopten.",
    ),
    (
        ("cumbre", "negocia", "diplomacia", "tratado", "acuerdo", "embajador", "presidente", "ministro", "onu"),
        "La negociación puede revelar alineamientos y límites entre los actores; el siguiente indicador será si se traduce en compromisos o cambios verificables.",
    ),
    (
        ("diplomacia cultural", "intercambio cultural", "patrimonio cultural", "unesco", "poder blando", "soft power"),
        "La cultura puede proyectar identidad e influencia y abrir espacios de diplomacia pública; el artículo no demuestra por sí solo un cambio de alineamientos, por lo que conviene observar la recepción y los acuerdos concretos.",
    ),
    (
        ("ceo", "consejero delegado", "multinacional", "transnacional", "nvidia", "tsmc", "spacex", "tesla", "magnate"),
        "La actuación de una empresa o figura empresarial con alcance internacional puede afectar el acceso a capital, mercados o tecnologías estratégicas; conviene distinguir sus intereses comerciales de las decisiones estatales y observar la respuesta regulatoria.",
    ),
    (
        ("salud global", "cooperacion sanitaria", "pandemia", "oms", "hambruna", "crisis humanitaria", "refugiados"),
        "La dimensión humanitaria o sanitaria puede exigir coordinación transfronteriza y afectar la estabilidad regional; el texto disponible no permite atribuir resultados sin datos sobre la respuesta y los actores involucrados.",
    ),
    (
        ("modelo de seguridad", "regimen de excepcion", "replica fuera", "replica enfrenta", "exportar el modelo"),
        "El debate sobre la posible réplica de un modelo de seguridad convierte una política doméstica en referencia regional; su influencia dependerá de límites legales, resultados verificables y decisiones de otros gobiernos.",
    ),
]

INTERNATIONAL_GEO_KEYWORDS = [
    "geopolitic", "otan", "nato", "brics", "politica exterior", "relaciones exteriores",
    "relaciones internacionales", "diplomaci", "cumbre", "tratado", "sancion", "arancel",
    "comercio internacional", "frontera", "disputa territorial", "ocupacion", "mar rojo",
    "ormuz", "malaca", "ruta maritima", "estrecho", "exportacion", "importacion",
    "visado", "exencion de visado", "patrimonio cultural", "unesco",
    "intercambio cultural", "poder blando", "soft power", "acuerdo de paz",
    "replica fuera", "replica enfrenta", "exportar el modelo",
]

STRATEGIC_GEO_KEYWORDS = [
    "guerra", "conflicto armado", "invasion", "ataque transfronterizo", "ataque militar",
    "ofensiva", "misil", "ejercicios militares", "maniobras militares", "operacion militar",
    "ataque", "ocupado", "tropas", "patrulla", "avion de combate", "cazas",
    "seguridad regional", "seguridad internacional", "defensa regional", "energia", "petroleo",
    "gas", "nuclear", "semiconductor", "chip", "litio", "mineral critico", "cadena de suministro",
    "tecnologia espacial", "estacion espacial", "programa espacial", "espacial",
]

POLITICAL_CHANGE_KEYWORDS = [
    "gobierno", "coalicion", "eleccion", "presidente", "presidencia", "primer ministro",
    "parlamento", "formar gobierno",
]

GOVERNMENT_FORMATION_KEYWORDS = [
    "formacion de gobierno", "formacion del gobierno", "formar gobierno",
    "coalicion de gobierno", "coalicion parlamentaria", "cambio de gobierno",
]

REGION_KEYWORDS = {
    "norteamerica": ["estados unidos", "ee. uu.", "washington", "canadá", "canada", "ottawa", "norad", "pentágono", "casa blanca", "reserva federal"],
    "indo-pacifico": ["china", "taiwán", "taiwan", "japón", "japon", "corea", "india", "pacífico", "pacifico", "malaca", "filipinas", "australia", "asean"],
    "europa-eurasia": ["europa", "ucrania", "rusia", "otan", "bruselas", "alemania", "francia", "reino unido", "ártico", "artico", "cáucaso", "kazajistán", "turquía"],
    "america-latina": ["américa latina", "latinoamérica", "méxico", "brasil", "argentina", "chile", "colombia", "perú", "venezuela", "panamá", "bolivia", "litio", "mercosur"],
    "oriente-medio": ["oriente medio", "medio oriente", "israel", "gaza", "irán", "iran", "siria", "líbano", "arabia saudita", "yemen", "mar rojo", "ormuz", "qatar", "catar"],
}


def slugify(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-zA-Z0-9\s-]", "", norm).strip().lower()
    return re.sub(r"[-\s]+", "-", cleaned)[:72].strip("-") or "analisis-geopolitico"


def strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()


def classify_region(text: str) -> tuple[str, str]:
    lower = text.lower()
    best_region = "europa-eurasia"
    best_score = 0
    for region, keywords in REGION_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in lower)
        if score > best_score:
            best_score = score
            best_region = region
    return best_region, REGIONS[best_region]["label"]


def is_geopolitical(text: str) -> bool:
    normalized = _normalize_text(text)
    has_international_signal = any(keyword in normalized for keyword in INTERNATIONAL_GEO_KEYWORDS)
    if has_international_signal:
        return True

    has_regional_actor = any(
        _normalize_text(keyword) in normalized
        for keywords in REGION_KEYWORDS.values()
        for keyword in keywords
    )
    has_strategic_issue = any(keyword in normalized for keyword in STRATEGIC_GEO_KEYWORDS)
    has_political_change = any(keyword in normalized for keyword in POLITICAL_CHANGE_KEYWORDS)
    has_business_influence = any(
        keyword in normalized
        for keyword in (
            "ceo", "consejero delegado", "magnate", "inversor", "multinacional", "nvidia"
        )
    )
    return has_regional_actor and (
        has_strategic_issue or has_political_change or has_business_influence
    )


def _story_tokens(text: str) -> set[str]:
    normalized = _normalize_text(text)
    return {
        token for token in re.findall(r"[a-z0-9]{3,}", normalized)
        if token not in MATCH_STOP_WORDS and not token.isdigit()
    }


def _same_story(first: dict, second: dict) -> bool:
    first_title = _story_tokens(first["title"])
    second_title = _story_tokens(second["title"])
    shared_title = first_title & second_title
    title_overlap = len(shared_title) / max(1, min(len(first_title), len(second_title)))
    if len(shared_title) >= 2 and title_overlap >= 0.6:
        return True

    first_terms = _story_tokens(f"{first['title']} {first['description']}")
    second_terms = _story_tokens(f"{second['title']} {second['description']}")
    shared_terms = first_terms & second_terms
    content_overlap = len(shared_terms) / max(1, min(len(first_terms), len(second_terms)))
    return len(shared_title) >= 1 and len(shared_terms) >= 4 and content_overlap >= 0.35


def _group_feed_items(items: list[dict]) -> list[list[dict]]:
    groups: list[list[dict]] = []
    for item in items:
        matching_group = next(
            (group for group in groups if any(_same_story(item, member) for member in group)),
            None,
        )
        if matching_group is None:
            groups.append([item])
        else:
            matching_group.append(item)
    return groups


def _geopolitical_analysis(text: str) -> str:
    if not is_geopolitical(text):
        return (
            "Con la información archivada no se identifica una conexión directa con relaciones "
            "internacionales, diplomacia, influencia transnacional o seguridad; por ello no se "
            "formula una conclusión geopolítica."
        )

    normalized = _normalize_text(text)
    has_government_formation = any(
        keyword in normalized for keyword in GOVERNMENT_FORMATION_KEYWORDS
    )
    if has_government_formation:
        region_label = classify_region(text)[1]
        return (
            f"La formación de gobierno en un actor de {region_label} puede reorientar sus prioridades "
            "de política exterior y seguridad regional. Las reseñas RSS no detallan compromisos concretos; "
            "ese posible efecto debe comprobarse en las decisiones posteriores."
        )

    relevant_lenses = [
        (sum(normalized.count(keyword) for keyword in keywords), analysis)
        for keywords, analysis in ANALYSIS_LENSES
    ]
    relevant_lenses = sorted(
        (entry for entry in relevant_lenses if entry[0] > 0),
        key=lambda entry: entry[0],
        reverse=True,
    )
    if not relevant_lenses:
        return (
            "El contenido apunta a una dimensión internacional, pero los datos archivados no bastan "
            "para establecer su efecto; habrá que observar decisiones y consecuencias verificables."
        )
    return " ".join(analysis for _, analysis in relevant_lenses[:2])


def _article_source_contrast(article: dict) -> str:
    sources = [
        source for source in article.get("sources", [])
        if source.get("name") and source.get("url")
    ]
    if len(sources) >= 2:
        names = ", ".join(source["name"] for source in sources)
        return (
            f"Contraste de cobertura: el registro conserva enlaces a {names}. "
            "Estos enlaces permiten cotejar los reportes, pero no constituyen una verificación "
            "independiente realizada para esta actualización."
        )

    if len(sources) == 1:
        return (
            f"Contraste de cobertura: solo hay un enlace registrado ({sources[0]['name']}); "
            "el archivo no permite confirmar una segunda cobertura independiente."
        )

    if article.get("source_url") and article.get("source_name"):
        return (
            f"Contraste de cobertura: se conserva una fuente enlazada ({article['source_name']}); "
            "el archivo no permite confirmar una segunda cobertura independiente."
        )

    if article.get("source_name"):
        return (
            f"Contraste de cobertura: la ficha menciona {article['source_name']}, "
            "pero no conserva un enlace externo verificable ni una segunda fuente."
        )

    return (
        "Contraste de cobertura: la ficha no conserva enlaces a medios; no es posible comprobar "
        "una cobertura independiente con la información archivada."
    )


def _refresh_article_analysis(article: dict) -> dict:
    generated_prefixes = (
        "Contraste de cobertura:",
        "Relevancia geopolítica:",
        "Lectura geopolítica provisional:",
    )
    body = [
        paragraph for paragraph in article.get("body", [])
        if not paragraph.startswith(generated_prefixes)
    ]
    source_text = " ".join(
        [article.get("title", ""), article.get("excerpt", ""), *body]
    )
    article["body"] = body + [
        _article_source_contrast(article),
        (
            f"Relevancia geopolítica: {_geopolitical_analysis(source_text)} "
            "Es una lectura editorial basada en el contenido archivado, no una verificación "
            "independiente de los hechos."
        ),
    ]
    return article


def _build_story_article(group: list[dict], today_str: str) -> dict:
    primary = max(group, key=lambda report: len(report["description"]))
    title = primary["title"]
    combined_text = " ".join(
        f"{report['title']} {report['description']}" for report in group
    )
    region, region_label = classify_region(combined_text)

    sources = []
    seen_sources = set()
    for report in group:
        if report["source_name"] not in seen_sources:
            sources.append({"name": report["source_name"], "url": report["link"]})
            seen_sources.add(report["source_name"])

    description = primary["description"]
    excerpt = description[:220].rsplit(" ", 1)[0] + "..." if len(description) > 220 else (description or title)
    if description:
        coverage = f"Resumen de la reseña RSS de {primary['source_name']}: {description[:420]}"
        if len(description) > 420:
            coverage = coverage.rsplit(" ", 1)[0] + "..."
    else:
        coverage = f"El reporte de {primary['source_name']} informa sobre: {title}."

    source_names = ", ".join(source["name"] for source in sources)
    contrast = (
        f"Contraste de cobertura: se encontraron reportes en {source_names}. "
        "La agrupación es automática y se basa en similitudes entre titulares y resúmenes; "
        "consulta cada enlace para comprobar el contexto y los detalles."
    )

    body = [
        coverage,
        contrast,
        f"Relevancia geopolítica: {_geopolitical_analysis(combined_text)} "
        "Es una interpretación preliminar basada en información RSS, no una verificación independiente de los hechos.",
    ]
    return {
        "slug": f"{today_str}-{slugify(title)}",
        "title": title,
        "excerpt": excerpt,
        "region": region,
        "region_label": region_label,
        "date": today_str,
        "read_time": "3 min",
        "source_name": f"EJE GLOBAL · {' / '.join(source['name'] for source in sources)}",
        "source_url": sources[0]["url"] if sources else "",
        "sources": sources,
        "is_dossier": False,
        "body": body,
    }


def fetch_rss_news(existing_articles: list[dict], max_new: int = 4) -> list[dict]:
    existing_titles = {a["title"].strip().lower() for a in existing_articles}
    existing_slugs = {a["slug"] for a in existing_articles}
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    feed_items: list[dict] = []

    for source_name, feed_url in RSS_FEEDS:
        try:
            req = urllib.request.Request(
                feed_url,
                headers={"User-Agent": "EjeGlobalBot/1.0 (+https://pages.github.com)"},
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                xml_bytes = resp.read()
            root = ET.fromstring(xml_bytes)
        except Exception as exc:
            print(f"[WARN] No se pudo leer {source_name} ({feed_url}): {exc}")
            continue

        items = root.findall(".//item")
        for item in items:
            title = strip_html(item.findtext("title", ""))
            desc = strip_html(item.findtext("description", ""))
            link = (item.findtext("link") or "").strip()

            parsed_link = urlparse(link)
            if (
                not title
                or title.lower() in existing_titles
                or parsed_link.scheme not in {"http", "https"}
                or not parsed_link.netloc
            ):
                continue
            combined = f"{title} {desc}"
            if not is_geopolitical(combined):
                continue

            feed_items.append({
                "title": title,
                "description": desc,
                "link": link,
                "source_name": source_name,
            })

    groups = _group_feed_items(feed_items)
    groups.sort(key=lambda group: len({report["source_name"] for report in group}), reverse=True)

    added: list[dict] = []
    for group in groups:
        if len(added) >= max_new:
            break
        if len({report["source_name"] for report in group}) < 2:
            continue
        article = _build_story_article(group, today_str)
        if article["slug"] in existing_slugs:
            continue
        added.append(article)
        existing_slugs.add(article["slug"])
    return added


def layout_head(
    title: str,
    description: str,
    rel_root: str,
    canonical_path: str,
    og_type: str = "website",
    json_ld: dict | None = None,
) -> str:
    ld_block = ""
    if json_ld:
        ld_json = json.dumps(json_ld, ensure_ascii=False, indent=2)
        ld_block = f'\n  <script type="application/ld+json">\n{ld_json}\n  </script>'

    return f"""<!DOCTYPE html>
<html lang="es" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(description)}" />
  <link rel="canonical" href="{SITE_URL}/{canonical_path.lstrip('/')}" />
  <meta property="og:type" content="{og_type}" />
  <meta property="og:title" content="{html.escape(title)}" />
  <meta property="og:description" content="{html.escape(description)}" />
  <meta property="og:site_name" content="EJE GLOBAL" />
  <meta name="twitter:card" content="summary" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&family=Newsreader:ital,opsz,wght@0,6..72,400;0,6..72,600;0,6..72,700;1,6..72,400&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="{rel_root}styles.css" />{ld_block}
</head>"""


def layout_header(rel_root: str, active: str = "") -> str:
    today_label = datetime.now(timezone.utc).strftime("%d %b %Y").upper()
    nav_items = [
        ("inicio", f"{rel_root}index.html", "Portada"),
        ("norteamerica", f"{rel_root}regiones/norteamerica.html", "Norteamérica"),
        ("indo-pacifico", f"{rel_root}regiones/indo-pacifico.html", "Indo-Pacífico"),
        ("europa-eurasia", f"{rel_root}regiones/europa-eurasia.html", "Europa y Eurasia"),
        ("america-latina", f"{rel_root}regiones/america-latina.html", "América Latina"),
        ("oriente-medio", f"{rel_root}regiones/oriente-medio.html", "Oriente Medio"),
        ("puntos-criticos", f"{rel_root}puntos-criticos.html", "Puntos Críticos"),
        ("dossiers", f"{rel_root}dossiers.html", "Dossiers"),
    ]
    links_html = "\n        ".join(
        f'<a href="{href}" class="{"active" if key == active else ""}">{label}</a>'
        for key, href, label in nav_items
    )

    return f"""<body>
  <div class="utility-bar">
    <div class="container utility-inner">
      <div class="ticker-wrap">
        <span class="ticker-badge">RADAR GLOBAL</span>
      </div>
      <span class="utility-meta">{today_label}</span>
    </div>
  </div>

  <header class="site-header">
    <div class="container">
      <div class="masthead">
        <a href="{rel_root}index.html" class="brand">
          <span class="brand-title">EJE GLOBAL</span>
          <span class="brand-sub">Observatorio de Geopolítica y Estrategia</span>
        </a>
        <div class="header-controls">
          <button class="theme-btn" id="theme-toggle" type="button" aria-label="Cambiar tema claro u oscuro">☾ Modo Oscuro</button>
          <button class="menu-toggle" id="menu-toggle" type="button" aria-label="Abrir menú" aria-expanded="false">
            <span></span><span></span><span></span>
          </button>
        </div>
      </div>
      <nav class="nav-bar" id="main-nav" aria-label="Secciones principales">
        {links_html}
      </nav>
    </div>
  </header>"""


def layout_footer(rel_root: str) -> str:
    return f"""  <footer class="site-footer">
    <div class="container footer-grid">
      <div class="footer-links">
        <a href="{rel_root}index.html">Portada</a>
        <a href="{rel_root}puntos-criticos.html">Puntos Críticos</a>
        <a href="{rel_root}dossiers.html">Dossiers</a>
        <a href="{rel_root}sitemap.xml">Sitemap SEO</a>
      </div>
    </div>
  </footer>
  <script src="{rel_root}app.js"></script>
</body>
</html>"""


def render_card(article: dict, rel_root: str) -> str:
    href = f"{rel_root}articulos/{article['slug']}.html"
    return f"""        <article class="editorial-card">
          <div>
            <div class="meta-line">
              <span class="kicker">{html.escape(article['region_label'])}</span>
              <span>{html.escape(article['date'])} · {html.escape(article['read_time'])}</span>
            </div>
            <h3><a href="{href}">{html.escape(article['title'])}</a></h3>
            <p>{html.escape(article['excerpt'])}</p>
          </div>
          <a class="card-read" href="{href}">Leer artículo completo →</a>
        </article>"""


def build_index(articles: list[dict]) -> None:
    lead = articles[0]
    briefs = articles[1:5]
    latest = articles[1:7]

    briefs_html = "\n".join(
        f"""          <article class="brief-item">
            <span class="kicker">{html.escape(a['region_label'])}</span>
            <h3><a href="articulos/{a['slug']}.html">{html.escape(a['title'])}</a></h3>
            <p>{html.escape(a['date'])} · {html.escape(a['source_name'])}</p>
          </article>"""
        for a in briefs
    )

    cards_html = "\n".join(render_card(a, "") for a in latest)
    json_ld = {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "name": "EJE GLOBAL",
        "url": f"{SITE_URL}/index.html",
        "description": "Observatorio independiente de geopolítica, rutas estratégicas, energía y equilibrio de poder global.",
    }

    content = (
        layout_head(
            "EJE GLOBAL — Análisis Geopolítico y Estrategia Internacional",
            "Portal editorial de geopolítica con cobertura diaria por regiones, corredores marítimos y dossiers estratégicos.",
            "",
            "index.html",
            "website",
            json_ld,
        )
        + "\n"
        + layout_header("", "inicio")
        + f"""
  <main>
    <section class="lead-section">
      <div class="container lead-grid">
        <article class="lead-story">
          <div class="meta-line">
            <span class="kicker">PORTADA · {html.escape(lead['region_label'])}</span>
            <span>{html.escape(lead['date'])} · {html.escape(lead['read_time'])} lectura</span>
          </div>
          <h1><a href="articulos/{lead['slug']}.html">{html.escape(lead['title'])}</a></h1>
          <p class="lead-excerpt">{html.escape(lead['excerpt'])}</p>
          <a class="btn btn-primary" href="articulos/{lead['slug']}.html">Leer análisis principal →</a>
          <a class="btn btn-outline" href="puntos-criticos.html">Explorar puntos críticos</a>
        </article>

        <aside class="sidebar-briefs" aria-label="Últimos despachos">
          <h2>Últimos despachos</h2>
{briefs_html}
        </aside>
      </div>
    </section>

    <section class="section">
      <div class="container">
        <div class="section-head">
          <h2>Cobertura reciente</h2>
          <a class="section-link" href="regiones/indo-pacifico.html">Explorar por regiones →</a>
        </div>
        <div class="articles-grid">
{cards_html}
        </div>
      </div>
    </section>

    <section class="section section-alt">
      <div class="container newsletter-box">
        <div>
          <span class="kicker">EDICIÓN AUTOMATIZADA</span>
          <h2>Actualización diaria en GitHub Pages</h2>
        </div>
        <form class="newsletter-form" id="newsletter-form">
          <label for="email-input" class="sr-only">Correo electrónico</label>
          <input type="email" id="email-input" placeholder="tu@correo.com" required />
          <button type="submit" class="btn btn-primary">Suscribirse</button>
          <p class="form-feedback" id="form-feedback" aria-live="polite"></p>
        </form>
      </div>
    </section>
  </main>
"""
        + layout_footer("")
    )
    (ROOT / "index.html").write_text(content, encoding="utf-8")


def build_region_pages(articles: list[dict]) -> None:
    REGIONS_DIR.mkdir(parents=True, exist_ok=True)
    for region_key, info in REGIONS.items():
        region_articles = [a for a in articles if a["region"] == region_key]
        cards_html = "\n".join(render_card(a, "../") for a in region_articles) or "<p>No hay artículos publicados aún en esta región.</p>"
        json_ld = {
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": info["title"],
            "description": info["description"],
            "url": f"{SITE_URL}/regiones/{region_key}.html",
        }
        content = (
            layout_head(
                f"{info['title']} | EJE GLOBAL",
                info["description"],
                "../",
                f"regiones/{region_key}.html",
                "website",
                json_ld,
            )
            + "\n"
            + layout_header("../", region_key)
            + f"""
  <main class="section">
    <div class="container">
      <div class="breadcrumbs">
        <a href="../index.html">Portada</a> / <span>{html.escape(info['label'])}</span>
      </div>
      <div class="section-head">
        <div>
          <span class="kicker">SECCIÓN REGIONAL</span>
          <h1>{html.escape(info['label'])}</h1>
          <p>{html.escape(info['description'])}</p>
        </div>
      </div>
      <div class="articles-grid">
{cards_html}
      </div>
    </div>
  </main>
"""
            + layout_footer("../")
        )
        (REGIONS_DIR / f"{region_key}.html").write_text(content, encoding="utf-8")


def build_article_pages(articles: list[dict]) -> None:
    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)
    for idx, article in enumerate(articles):
        paragraphs = "\n          ".join(f"<p>{html.escape(p)}</p>" for p in article["body"])
        source_html = ""
        if article.get("sources"):
            lis = "".join(
                f'<li><a href="{html.escape(s["url"])}" target="_blank" rel="noopener noreferrer">{html.escape(s["name"])}</a></li>'
                if s.get("url") else f'<li>{html.escape(s["name"])}</li>'
                for s in article["sources"]
            )
            source_html = f"""
          <aside class="source-box" aria-label="Fuentes y agencias consultadas">
            <strong>Fuentes y agencias de referencia:</strong>
            <ul>{lis}</ul>
          </aside>"""
        elif article.get("source_name"):
            link_part = (
                f' — <a href="{html.escape(article["source_url"])}" target="_blank" rel="noopener noreferrer">Consultar despacho original</a>'
                if article.get("source_url") else ""
            )
            source_html = f"""
          <aside class="source-box" aria-label="Fuentes y agencias consultadas">
            <strong>Fuentes y agencias de referencia:</strong> {html.escape(article['source_name'])}{link_part}
          </aside>"""

        related = [a for a in articles if a["slug"] != article["slug"]][:3]
        related_html = "\n".join(
            f"""          <article class="brief-item">
            <span class="kicker">{html.escape(r['region_label'])}</span>
            <h3><a href="{r['slug']}.html">{html.escape(r['title'])}</a></h3>
            <p>{html.escape(r['date'])}</p>
          </article>"""
            for r in related
        )

        json_ld = {
            "@context": "https://schema.org",
            "@type": "NewsArticle",
            "headline": article["title"],
            "description": article["excerpt"],
            "datePublished": article["date"],
            "author": {"@type": "Organization", "name": article.get("source_name", "EJE GLOBAL")},
            "publisher": {"@type": "Organization", "name": "EJE GLOBAL"},
            "mainEntityOfPage": f"{SITE_URL}/articulos/{article['slug']}.html",
        }

        content = (
            layout_head(
                f"{article['title']} | EJE GLOBAL",
                article["excerpt"],
                "../",
                f"articulos/{article['slug']}.html",
                "article",
                json_ld,
            )
            + "\n"
            + layout_header("../", article["region"])
            + f"""
  <main class="container">
    <nav class="breadcrumbs" aria-label="Ruta de navegación">
      <a href="../index.html">Portada</a> /
      <a href="../regiones/{article['region']}.html">{html.escape(article['region_label'])}</a> /
      <span>Artículo</span>
    </nav>

    <div class="article-layout">
      <article>
        <header class="article-header">
          <div class="meta-line">
            <span class="kicker">{html.escape(article['region_label'])}</span>
            <span>{html.escape(article['date'])} · {html.escape(article['read_time'])}</span>
          </div>
          <h1>{html.escape(article['title'])}</h1>
          <p class="article-deck">{html.escape(article['excerpt'])}</p>
        </header>

        <div class="article-prose">
          {paragraphs}{source_html}
        </div>
      </article>

      <aside class="sidebar-briefs" aria-label="Lecturas relacionadas">
        <h2>Lecturas relacionadas</h2>
{related_html}
      </aside>
    </div>
  </main>
"""
            + layout_footer("../")
        )
        (ARTICLES_DIR / f"{article['slug']}.html").write_text(content, encoding="utf-8")


def build_chokepoints_page() -> None:
    content = (
        layout_head(
            "Puntos Críticos del Comercio y la Energía | EJE GLOBAL",
            "Análisis interactivo de los principales estrechos y canales marítimos: Malaca, Ormuz, Suez y Panamá.",
            "",
            "puntos-criticos.html",
        )
        + "\n"
        + layout_header("", "puntos-criticos")
        + """
  <main class="section">
    <div class="container">
      <div class="breadcrumbs">
        <a href="index.html">Portada</a> / <span>Puntos Críticos</span>
      </div>
      <div class="section-head">
        <div>
          <span class="kicker">GEOGRAFÍA DEL PODER</span>
          <h1>Puntos críticos del comercio y la energía</h1>
          <p>Selecciona un nodo estratégico para consultar su volumen de tránsito, riesgos geopolíticos y actores involucrados.</p>
        </div>
      </div>

      <div class="chokepoints-grid">
        <div class="choke-list">
          <button class="choke-btn active" type="button" data-choke="malaca">
            <span class="kicker">01 · ASIA</span>
            <strong>Estrecho de Malaca</strong>
            <small>Conector entre el Índico y el Pacífico</small>
          </button>
          <button class="choke-btn" type="button" data-choke="ormuz">
            <span class="kicker">02 · GOLFO PÉRSICO</span>
            <strong>Estrecho de Ormuz</strong>
            <small>Arteria energética de hidrocarburos</small>
          </button>
          <button class="choke-btn" type="button" data-choke="suez">
            <span class="kicker">03 · MAR ROJO</span>
            <strong>Canal de Suez y Bab el-Mandeb</strong>
            <small>Ruta directa Europa - Asia</small>
          </button>
          <button class="choke-btn" type="button" data-choke="panama">
            <span class="kicker">04 · AMÉRICA</span>
            <strong>Canal de Panamá</strong>
            <small>Puente interoceánico</small>
          </button>
        </div>
        <div class="choke-panel" id="choke-panel" aria-live="polite"></div>
      </div>
    </div>
  </main>
"""
        + layout_footer("")
    )
    (ROOT / "puntos-criticos.html").write_text(content, encoding="utf-8")


def build_dossiers_page(articles: list[dict]) -> None:
    dossiers = [a for a in articles if a.get("is_dossier")]
    cards_html = "\n".join(render_card(a, "") for a in dossiers)
    content = (
        layout_head(
            "Dossiers Estratégicos | EJE GLOBAL",
            "Informes temáticos en profundidad sobre minerales críticos, cables submarinos y rutas del Ártico.",
            "",
            "dossiers.html",
        )
        + "\n"
        + layout_header("", "dossiers")
        + f"""
  <main class="section">
    <div class="container">
      <div class="breadcrumbs">
        <a href="index.html">Portada</a> / <span>Dossiers</span>
      </div>
      <div class="section-head">
        <div>
          <span class="kicker">SERIES ESPECIALES</span>
          <h1>Dossiers de lectura profunda</h1>
          <p>Investigaciones temáticas de largo plazo sobre recursos, infraestructura digital y cambios geográficos.</p>
        </div>
      </div>
      <div class="articles-grid">
{cards_html}
      </div>
    </div>
  </main>
"""
        + layout_footer("")
    )
    (ROOT / "dossiers.html").write_text(content, encoding="utf-8")


def build_sitemap(articles: list[dict]) -> None:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    urls = [
        ("index.html", today, "1.0"),
        ("puntos-criticos.html", today, "0.8"),
        ("dossiers.html", today, "0.8"),
    ]
    for region in REGIONS:
        urls.append((f"regiones/{region}.html", today, "0.8"))
    for a in articles:
        urls.append((f"articulos/{a['slug']}.html", a["date"], "0.9"))

    entries = "\n".join(
        f"""  <url>
    <loc>{SITE_URL}/{path}</loc>
    <lastmod>{lastmod}</lastmod>
    <priority>{prio}</priority>
  </url>"""
        for path, lastmod, prio in urls
    )
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{entries}
</urlset>
"""
    (ROOT / "sitemap.xml").write_text(xml, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-only", action="store_true", help="Reconstruye HTML sin consultar RSS")
    parser.add_argument(
        "--refresh-analysis",
        action="store_true",
        help="Actualiza el análisis editorial de artículos existentes sin consultar RSS",
    )
    args = parser.parse_args()

    articles = json.loads(DATA_FILE.read_text(encoding="utf-8"))

    if args.refresh_analysis:
        articles = [_refresh_article_analysis(article) for article in articles]
        DATA_FILE.write_text(
            json.dumps(articles, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"[OK] Se actualizó el análisis de {len(articles)} artículos.")
    elif not args.build_only:
        new_items = fetch_rss_news(articles, max_new=30)
        if new_items:
            articles = new_items + articles
            # Mantiene hasta 300 artículos para cubrir múltiples ediciones diarias
            articles = articles[:300]
            DATA_FILE.write_text(json.dumps(articles, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[OK] Se agregaron {len(new_items)} noticias nuevas.")
        else:
            print("[INFO] No se encontraron noticias nuevas con contraste multifuente o los feeds no respondieron.")

    build_index(articles)
    build_region_pages(articles)
    build_article_pages(articles)
    build_chokepoints_page()
    build_dossiers_page(articles)
    build_sitemap(articles)
    print(f"[OK] Sitio generado: {len(articles)} artículos + regiones + sitemap.xml")


if __name__ == "__main__":
    main()
