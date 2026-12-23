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
import hashlib
import html
import json
import re
import sys
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, quote_plus, urlencode, urlparse, urlsplit, urlunsplit
from uuid import NAMESPACE_URL, uuid5

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eje_global import ARCHIVE_DIR
from eje_global.ai.language import _normalize_code as normalize_lang_code
from eje_global.ai.language import (
    detect_item_language,
    should_route_to_global,
    transliterate_to_latin,
)
from eje_global.archive.store import ArchiveStore
from eje_global.archive.writer import rebuild_articles_projection, upsert_event_from_article
from eje_global.build.version import resolve_build_version

DATA_FILE = ROOT / "data" / "articles.json"
ARCHIVE_ROOT = ARCHIVE_DIR
TAXONOMY_FILE = ROOT / "config" / "taxonomy.json"
ARTICLES_DIR = ROOT / "articulos"
REGIONS_DIR = ROOT / "regiones"

SITE_URL = "https://geopolitycs.com"
MAX_FEED_BYTES = 2 * 1024 * 1024
DEFAULT_MIN_LOOKBACK_DAYS = 3
MAX_LOOKBACK_DAYS = 14
DEFAULT_DAILY_MAX_NEW = 45
MAX_CATCHUP_NEW = 100
SPANISH_MONTHS = {
    1: "ENE", 2: "FEB", 3: "MAR", 4: "ABR", 5: "MAY", 6: "JUN",
    7: "JUL", 8: "AGO", 9: "SEP", 10: "OCT", 11: "NOV", 12: "DIC",
}

REGIONS = {
    "norteamerica": {
        "label": "Norteamérica",
        "title": "Norteamérica — Estrategia, Comercio, Tecnología y Defensa",
        "description": "Análisis geopolítico de Estados Unidos y Canadá: política comercial, IA, energía, seguridad hemisférica y el Ártico.",
    },
    "indo-pacifico": {
        "label": "Indo-Pacífico",
        "title": "Indo-Pacífico y Oceanía — Geopolítica, Semiconductores y Rutas Marítimas",
        "description": "Análisis sobre Asia Oriental, Sudeste Asiático, Asia Meridional y Oceanía (Australia, Nueva Zelanda y Estados insulares del Pacífico): Estrecho de Malaca, China, Taiwán, Japón, India, ASEAN y cadenas tecnológicas.",
    },
    "europa-eurasia": {
        "label": "Europa y Eurasia",
        "title": "Europa y Eurasia — Seguridad, Energía y Corredores Continentales",
        "description": "Cobertura estratégica sobre la Unión Europea, OTAN, Ucrania, Rusia, el Cáucaso, Asia Central, Turquía y el Ártico.",
    },
    "america-latina": {
        "label": "América Latina",
        "title": "América Latina y el Caribe — Minerales Críticos, Comercio y Diplomacia",
        "description": "Análisis geopolítico de América Latina y el Caribe: litio, Canal de Panamá, integración regional, soberanía y relaciones con grandes potencias.",
    },
    "oriente-medio": {
        "label": "Oriente Medio",
        "title": "Oriente Medio — Energía, Mar Rojo y Equilibrio Regional",
        "description": "Seguimiento estratégico del Golfo Pérsico, Estrecho de Ormuz, Mar Rojo, Bab el-Mandeb y diplomacia regional.",
    },
    "africa": {
        "label": "África",
        "title": "África — Seguridad, Recursos y Gobernanza Regional",
        "description": "Cobertura de seguridad, diplomacia, recursos, integración regional y relaciones internacionales en los 54 Estados africanos.",
    },
    "global": {
        "label": "Agenda global",
        "title": "Agenda global — Orden Internacional y Gobernanza",
        "description": "Temas transregionales sobre orden internacional, instituciones, multipolaridad, desafíos globales y cobertura internacional en otros idiomas.",
    },
}

RSS_FEEDS = [
    # Agencias y medios globales de referencia
    ("Reuters World", "https://news.google.com/rss/search?q=site:reuters.com+world+geopolitics&hl=en-US&gl=US&ceid=US:en"),
    ("AFP Internacional", "https://news.google.com/rss/search?q=AFP+geopolitics+OR+diplomacy&hl=en-US&gl=US&ceid=US:en"),
    ("Agencia EFE", "https://news.google.com/rss/search?q=site:efe.com+mundo+OR+internacional&hl=es-419&gl=CO&ceid=CO:es-419"),
    ("Associated Press World", "https://news.google.com/rss/search?q=site:apnews.com+world+news&hl=en-US&gl=US&ceid=US:en"),
    ("CNN World", "https://news.google.com/rss/search?q=site:edition.cnn.com+world&hl=en-US&gl=US&ceid=US:en"),
    ("CNN en Español", "https://news.google.com/rss/search?q=site:cnnespanol.cnn.com+mundo+OR+internacional&hl=es-419&gl=CO&ceid=CO:es-419"),
    ("New York Times World", "https://rss.nytimes.com/services/xml/rss/nyt/World.xml"),
    ("New York Times Americas", "https://rss.nytimes.com/services/xml/rss/nyt/Americas.xml"),
    ("BBC Mundo", "https://feeds.bbci.co.uk/mundo/internacional/rss.xml"),
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("DW Español", "https://rss.dw.com/xml/rss-sp-all"),
    ("France 24 Español", "https://www.france24.com/es/rss"),
    ("France 24 English", "https://www.france24.com/en/rss"),
    ("ONU Noticias", "https://news.un.org/feed/subscribe/es/news/all/rss.xml"),
    ("ONU Comunicados", "https://press.un.org/en/rss.xml"),
    ("OMS Noticias", "https://www.who.int/rss-feeds/news-english.xml"),
    # América Latina
    ("El Tiempo Mundo", "https://www.eltiempo.com/rss/mundo.xml"),
    ("El Espectador Mundo", "https://www.elespectador.com/arc/outboundfeeds/discover/category/mundo/"),
    ("Infobae América", "https://www.infobae.com/arc/outboundfeeds/rss/category/america/"),
    ("EL PAÍS América", "https://feeds.elpais.com/mrss-s/pages/ep/site/elpais.com/section/america/portada"),
    ("MercoPress", "https://en.mercopress.com/rss/"),
    # Norteamérica y análisis estratégico
    ("CBC World", "https://www.cbc.ca/webfeed/rss/rss-world"),
    ("NPR World", "https://feeds.npr.org/1004/rss.xml"),
    ("Defense One", "https://www.defenseone.com/rss/all/"),
    ("Foreign Affairs", "https://www.foreignaffairs.com/rss.xml"),
    ("Foreign Policy", "https://foreignpolicy.com/feed/"),
    ("CSIS Analysis", "https://news.google.com/rss/search?q=site:csis.org/analysis&hl=en-US&gl=US&ceid=US:en"),
    # Europa y Eurasia
    ("EL PAÍS Internacional", "https://feeds.elpais.com/mrss-s/pages/ep/site/elpais.com/section/internacional/portada"),
    ("ABC Internacional", "https://www.abc.es/rss/feeds/abc_Internacional.xml"),
    ("The Guardian World", "https://www.theguardian.com/world/rss"),
    ("Euronews", "https://www.euronews.com/rss?level=theme&name=news"),
    ("Politico Europe", "https://www.politico.eu/feed/"),
    ("The Moscow Times", "https://www.themoscowtimes.com/rss/news"),
    ("Meduza", "https://meduza.io/rss/en/all"),
    ("Kyiv Independent", "https://kyivindependent.com/feed/rss/"),
    # Indo-Pacífico
    ("The Diplomat", "https://thediplomat.com/feed/"),
    ("SCMP Asia", "https://www.scmp.com/rss/91/feed"),
    ("The Japan Times", "https://www.japantimes.co.jp/feed/"),
    ("The Hindu International", "https://www.thehindu.com/news/international/feeder/default.rss"),
    # Oriente Medio y África
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("Middle East Eye", "https://www.middleeasteye.net/rss"),
    ("Africanews", "https://www.africanews.com/feed/rss"),
    # --- Ampliación prioritaria en español (medios europeos, latinoamericanos y agencias) ---
    ("RFI Español", "https://www.rfi.fr/es/rss"),
    ("Euronews Español", "https://es.euronews.com/rss?level=theme&name=news"),
    ("El Mundo Internacional", "https://e00-elmundo.uecdn.es/elmundo/rss/internacional.xml"),
    ("La Vanguardia Internacional", "https://www.lavanguardia.com/rss/internacional.xml"),
    ("elDiario.es Internacional", "https://www.eldiario.es/rss/internacional/"),
    ("20minutos Internacional", "https://www.20minutos.es/rss/internacional/"),
    ("Europa Press Internacional", "https://www.europapress.es/rss/rss.aspx?ch=00069"),
    ("BBC Mundo América Latina", "https://feeds.bbci.co.uk/mundo/america_latina/rss.xml"),
    ("France 24 América Latina", "https://www.france24.com/es/am%C3%A9rica-latina/rss"),
    ("Clarín Mundo", "https://www.clarin.com/rss/mundo/"),
    ("La Nación Mundo", "https://www.lanacion.com.ar/arc/outboundfeeds/rss/category/el-mundo/?outputType=xml"),
    ("Infobae Mundo", "https://www.infobae.com/arc/outboundfeeds/rss/category/america/mundo/"),
    ("El Comercio Mundo", "https://elcomercio.pe/arcio/rss/category/mundo/"),
    ("RPP Perú Mundo", "https://rpp.pe/feed/mundo"),
    ("El Colombiano Internacional", "https://www.elcolombiano.com/rss/internacional.xml"),
    ("Semana Mundo", "https://www.semana.com/arc/outboundfeeds/rss/category/mundo/"),
    # --- Referencias internacionales por idioma relevante (para contraste en Agenda Global) ---
    # Francés (fr)
    ("France 24 Français", "https://www.france24.com/fr/rss"),
    ("RFI Français", "https://www.rfi.fr/fr/rss"),
    ("Le Monde International", "https://www.lemonde.fr/international/rss_full.xml"),
    ("BBC Afrique", "https://feeds.bbci.co.uk/afrique/rss.xml"),
    # Alemán (de)
    ("DW Deutsch", "https://rss.dw.com/xml/rss-de-all"),
    ("Tagesschau Ausland", "https://www.tagesschau.de/ausland/index~rss2.xml"),
    ("SRF International", "https://www.srf.ch/news/bnf/rss/1922"),
    # Portugués (pt)
    ("BBC News Brasil", "https://feeds.bbci.co.uk/portuguese/rss.xml"),
    ("DW Brasil", "https://rss.dw.com/xml/rss-br-all"),
    ("G1 Mundo", "https://g1.globo.com/rss/g1/mundo/"),
    # Italiano (it)
    ("ANSA Mondo", "https://www.ansa.it/sito/notizie/mondo/mondo_rss.xml"),
    ("Euronews Italiano", "https://it.euronews.com/rss?level=theme&name=news"),
    ("La Repubblica Esteri", "https://www.repubblica.it/rss/esteri/rss2.0.xml"),
    # Árabe (ar)
    ("Al Jazeera Arabic", "https://www.aljazeera.net/aljazeerarss/a7c186be-1baa-4bd4-9d80-a84db769f779/73d0e1b4-532f-45ef-b135-bfdff8b8cab9"),
    ("BBC Arabic", "https://feeds.bbci.co.uk/arabic/rss.xml"),
    ("France 24 Arabic", "https://www.france24.com/ar/rss"),
    # Ruso (ru)
    ("Meduza Russian", "https://meduza.io/rss/all"),
    ("BBC Russian", "https://feeds.bbci.co.uk/russian/rss.xml"),
    ("DW Russian", "https://rss.dw.com/xml/rss-ru-all"),
    # Ucraniano (uk)
    ("BBC Ukrainian", "https://feeds.bbci.co.uk/ukrainian/rss.xml"),
    ("DW Ukrainian", "https://rss.dw.com/xml/rss-ukr-all"),
    # Chino (zh)
    ("BBC Chinese", "https://feeds.bbci.co.uk/zhongwen/simp/rss.xml"),
    ("DW Chinese", "https://rss.dw.com/xml/rss-chi-all"),
    ("RFI Chinese", "https://www.rfi.fr/cn/rss"),
    # Japonés (ja)
    ("BBC Japanese", "https://feeds.bbci.co.uk/japanese/rss.xml"),
    ("NHK News International", "https://www3.nhk.or.jp/rss/news/cat6.xml"),
    # Coreano (ko)
    ("BBC Korean", "https://feeds.bbci.co.uk/korean/rss.xml"),
    ("Yonhap World KO", "https://www.yna.co.kr/rss/international.xml"),
    # Turco (tr)
    ("BBC Türkçe", "https://feeds.bbci.co.uk/turkce/rss.xml"),
    ("DW Türkçe", "https://rss.dw.com/xml/rss-tur-all"),
    ("Euronews Türkçe", "https://tr.euronews.com/rss?level=theme&name=news"),
    # Persa (fa)
    ("BBC Persian", "https://feeds.bbci.co.uk/persian/rss.xml"),
    ("RFI Persian", "https://www.rfi.fr/fa/rss"),
    # Hindi (hi)
    ("BBC Hindi", "https://feeds.bbci.co.uk/hindi/rss.xml"),
    ("NDTV Hindi World", "https://feeds.feedburner.com/ndtvkhabar-world"),
]

FEED_PROFILES = {
    "Reuters World": {"country": "GB", "region": "Europa", "publisher": "reuters", "type": "agencia", "language": "en"},
    "AFP Internacional": {"country": "FR", "region": "Europa", "publisher": "afp", "type": "agencia", "language": "en"},
    "Agencia EFE": {"country": "ES", "region": "Europa", "publisher": "efe", "type": "agencia", "language": "es"},
    "Associated Press World": {"country": "US", "region": "América del Norte", "publisher": "ap", "type": "agencia", "language": "en"},
    "CNN World": {"country": "US", "region": "América del Norte", "publisher": "cnn", "type": "medio-secundario", "language": "en"},
    "CNN en Español": {"country": "US", "region": "América del Norte", "publisher": "cnn-es", "type": "medio-secundario", "language": "es"},
    "New York Times World": {"country": "US", "region": "América del Norte", "publisher": "nyt", "type": "medio-secundario", "language": "en"},
    "New York Times Americas": {"country": "US", "region": "América del Norte", "publisher": "nyt", "type": "medio-secundario", "language": "en"},
    "BBC Mundo": {"country": "GB", "region": "Europa", "publisher": "bbc", "type": "medio-secundario", "language": "es"},
    "BBC World": {"country": "GB", "region": "Europa", "publisher": "bbc", "type": "medio-secundario", "language": "en"},
    "DW Español": {"country": "DE", "region": "Europa", "publisher": "dw", "type": "medio-secundario", "language": "es"},
    "France 24 Español": {"country": "FR", "region": "Europa", "publisher": "france24", "type": "medio-secundario", "language": "es"},
    "France 24 English": {"country": "FR", "region": "Europa", "publisher": "france24", "type": "medio-secundario", "language": "en"},
    "ONU Noticias": {"country": None, "region": "Internacional", "publisher": "un-news", "type": "medio-secundario", "language": "es"},
    "ONU Comunicados": {"country": None, "region": "Internacional", "publisher": "un-press", "type": "comunicado-oficial", "language": "en"},
    "OMS Noticias": {"country": None, "region": "Internacional", "publisher": "who", "type": "comunicado-oficial", "language": "en"},
    "El Tiempo Mundo": {"country": "CO", "region": "América Latina", "publisher": "eltiempo", "type": "medio-secundario", "language": "es"},
    "El Espectador Mundo": {"country": "CO", "region": "América Latina", "publisher": "elespectador", "type": "medio-secundario", "language": "es"},
    "Infobae América": {"country": "AR", "region": "América Latina", "publisher": "infobae", "type": "medio-secundario", "language": "es"},
    "EL PAÍS América": {"country": "ES", "region": "Europa", "publisher": "elpais", "type": "medio-secundario", "language": "es"},
    "MercoPress": {"country": "UY", "region": "América Latina", "publisher": "mercopress", "type": "medio-secundario", "language": "en"},
    "CBC World": {"country": "CA", "region": "América del Norte", "publisher": "cbc", "type": "medio-secundario", "language": "en"},
    "NPR World": {"country": "US", "region": "América del Norte", "publisher": "npr", "type": "medio-secundario", "language": "en"},
    "Defense One": {"country": "US", "region": "América del Norte", "publisher": "defense-one", "type": "medio-secundario", "language": "en"},
    "Foreign Affairs": {"country": "US", "region": "América del Norte", "publisher": "foreign-affairs", "type": "medio-secundario", "language": "en"},
    "Foreign Policy": {"country": "US", "region": "América del Norte", "publisher": "foreign-policy", "type": "medio-secundario", "language": "en"},
    "CSIS Analysis": {"country": "US", "region": "América del Norte", "publisher": "csis", "type": "medio-secundario", "language": "en"},
    "EL PAÍS Internacional": {"country": "ES", "region": "Europa", "publisher": "elpais", "type": "medio-secundario", "language": "es"},
    "ABC Internacional": {"country": "ES", "region": "Europa", "publisher": "abc", "type": "medio-secundario", "language": "es"},
    "The Guardian World": {"country": "GB", "region": "Europa", "publisher": "guardian", "type": "medio-secundario", "language": "en"},
    "Euronews": {"country": "FR", "region": "Europa", "publisher": "euronews", "type": "medio-secundario", "language": "en"},
    "Politico Europe": {"country": "BE", "region": "Europa", "publisher": "politico-eu", "type": "medio-secundario", "language": "en"},
    "The Moscow Times": {"country": "NL", "region": "Europa", "publisher": "moscow-times", "type": "medio-secundario", "language": "en"},
    "Meduza": {"country": "LV", "region": "Europa", "publisher": "meduza", "type": "medio-secundario", "language": "en"},
    "Kyiv Independent": {"country": "UA", "region": "Europa", "publisher": "kyiv-independent", "type": "medio-secundario", "language": "en"},
    "The Diplomat": {"country": "US", "region": "Asia-Pacífico", "publisher": "the-diplomat", "type": "medio-secundario", "language": "en"},
    "SCMP Asia": {"country": "HK", "region": "Asia-Pacífico", "publisher": "scmp", "type": "medio-secundario", "language": "en"},
    "The Japan Times": {"country": "JP", "region": "Asia-Pacífico", "publisher": "japan-times", "type": "medio-secundario", "language": "en"},
    "The Hindu International": {"country": "IN", "region": "Asia-Pacífico", "publisher": "the-hindu", "type": "medio-secundario", "language": "en"},
    "Al Jazeera": {"country": "QA", "region": "Oriente Medio", "publisher": "aljazeera", "type": "medio-secundario", "language": "en"},
    "Middle East Eye": {"country": "GB", "region": "Oriente Medio", "publisher": "middle-east-eye", "type": "medio-secundario", "language": "en"},
    "Africanews": {"country": "CG", "region": "África", "publisher": "africanews", "type": "medio-secundario", "language": "en"},
    # Ampliación en español
    "RFI Español": {"country": "FR", "region": "Europa", "publisher": "rfi", "type": "medio-secundario", "language": "es"},
    "Euronews Español": {"country": "FR", "region": "Europa", "publisher": "euronews", "type": "medio-secundario", "language": "es"},
    "El Mundo Internacional": {"country": "ES", "region": "Europa", "publisher": "elmundo", "type": "medio-secundario", "language": "es"},
    "La Vanguardia Internacional": {"country": "ES", "region": "Europa", "publisher": "lavanguardia", "type": "medio-secundario", "language": "es"},
    "elDiario.es Internacional": {"country": "ES", "region": "Europa", "publisher": "eldiario", "type": "medio-secundario", "language": "es"},
    "20minutos Internacional": {"country": "ES", "region": "Europa", "publisher": "20minutos", "type": "medio-secundario", "language": "es"},
    "Europa Press Internacional": {"country": "ES", "region": "Europa", "publisher": "europapress", "type": "agencia", "language": "es"},
    "BBC Mundo América Latina": {"country": "GB", "region": "Europa", "publisher": "bbc", "type": "medio-secundario", "language": "es"},
    "France 24 América Latina": {"country": "FR", "region": "Europa", "publisher": "france24", "type": "medio-secundario", "language": "es"},
    "Clarín Mundo": {"country": "AR", "region": "América Latina", "publisher": "clarin", "type": "medio-secundario", "language": "es"},
    "La Nación Mundo": {"country": "AR", "region": "América Latina", "publisher": "lanacion", "type": "medio-secundario", "language": "es"},
    "Infobae Mundo": {"country": "AR", "region": "América Latina", "publisher": "infobae", "type": "medio-secundario", "language": "es"},
    "El Comercio Mundo": {"country": "PE", "region": "América Latina", "publisher": "elcomercio", "type": "medio-secundario", "language": "es"},
    "RPP Perú Mundo": {"country": "PE", "region": "América Latina", "publisher": "rpp", "type": "medio-secundario", "language": "es"},
    "El Colombiano Internacional": {"country": "CO", "region": "América Latina", "publisher": "elcolombiano", "type": "medio-secundario", "language": "es"},
    "Semana Mundo": {"country": "CO", "region": "América Latina", "publisher": "semana", "type": "medio-secundario", "language": "es"},
    # Idiomas relevantes para contraste en Agenda Global
    "France 24 Français": {"country": "FR", "region": "Europa", "publisher": "france24", "type": "medio-secundario", "language": "fr"},
    "RFI Français": {"country": "FR", "region": "Europa", "publisher": "rfi", "type": "medio-secundario", "language": "fr"},
    "Le Monde International": {"country": "FR", "region": "Europa", "publisher": "lemonde", "type": "medio-secundario", "language": "fr"},
    "BBC Afrique": {"country": "GB", "region": "África", "publisher": "bbc", "type": "medio-secundario", "language": "fr"},
    "DW Deutsch": {"country": "DE", "region": "Europa", "publisher": "dw", "type": "medio-secundario", "language": "de"},
    "Tagesschau Ausland": {"country": "DE", "region": "Europa", "publisher": "tagesschau", "type": "medio-secundario", "language": "de"},
    "SRF International": {"country": "CH", "region": "Europa", "publisher": "srf", "type": "medio-secundario", "language": "de"},
    "BBC News Brasil": {"country": "GB", "region": "América Latina", "publisher": "bbc", "type": "medio-secundario", "language": "pt"},
    "DW Brasil": {"country": "DE", "region": "América Latina", "publisher": "dw", "type": "medio-secundario", "language": "pt"},
    "G1 Mundo": {"country": "BR", "region": "América Latina", "publisher": "g1", "type": "medio-secundario", "language": "pt"},
    "ANSA Mondo": {"country": "IT", "region": "Europa", "publisher": "ansa", "type": "agencia", "language": "it"},
    "Euronews Italiano": {"country": "FR", "region": "Europa", "publisher": "euronews", "type": "medio-secundario", "language": "it"},
    "La Repubblica Esteri": {"country": "IT", "region": "Europa", "publisher": "repubblica", "type": "medio-secundario", "language": "it"},
    "Al Jazeera Arabic": {"country": "QA", "region": "Oriente Medio", "publisher": "aljazeera", "type": "medio-secundario", "language": "ar"},
    "BBC Arabic": {"country": "GB", "region": "Oriente Medio", "publisher": "bbc", "type": "medio-secundario", "language": "ar"},
    "France 24 Arabic": {"country": "FR", "region": "Oriente Medio", "publisher": "france24", "type": "medio-secundario", "language": "ar"},
    "Meduza Russian": {"country": "LV", "region": "Europa", "publisher": "meduza", "type": "medio-secundario", "language": "ru"},
    "BBC Russian": {"country": "GB", "region": "Europa", "publisher": "bbc", "type": "medio-secundario", "language": "ru"},
    "DW Russian": {"country": "DE", "region": "Europa", "publisher": "dw", "type": "medio-secundario", "language": "ru"},
    "BBC Ukrainian": {"country": "GB", "region": "Europa", "publisher": "bbc", "type": "medio-secundario", "language": "uk"},
    "DW Ukrainian": {"country": "DE", "region": "Europa", "publisher": "dw", "type": "medio-secundario", "language": "uk"},
    "BBC Chinese": {"country": "GB", "region": "Asia-Pacífico", "publisher": "bbc", "type": "medio-secundario", "language": "zh"},
    "DW Chinese": {"country": "DE", "region": "Asia-Pacífico", "publisher": "dw", "type": "medio-secundario", "language": "zh"},
    "RFI Chinese": {"country": "FR", "region": "Asia-Pacífico", "publisher": "rfi", "type": "medio-secundario", "language": "zh"},
    "BBC Japanese": {"country": "GB", "region": "Asia-Pacífico", "publisher": "bbc", "type": "medio-secundario", "language": "ja"},
    "NHK News International": {"country": "JP", "region": "Asia-Pacífico", "publisher": "nhk", "type": "medio-secundario", "language": "ja"},
    "BBC Korean": {"country": "GB", "region": "Asia-Pacífico", "publisher": "bbc", "type": "medio-secundario", "language": "ko"},
    "Yonhap World KO": {"country": "KR", "region": "Asia-Pacífico", "publisher": "yonhap", "type": "agencia", "language": "ko"},
    "BBC Türkçe": {"country": "GB", "region": "Europa", "publisher": "bbc", "type": "medio-secundario", "language": "tr"},
    "DW Türkçe": {"country": "DE", "region": "Europa", "publisher": "dw", "type": "medio-secundario", "language": "tr"},
    "Euronews Türkçe": {"country": "FR", "region": "Europa", "publisher": "euronews", "type": "medio-secundario", "language": "tr"},
    "BBC Persian": {"country": "GB", "region": "Oriente Medio", "publisher": "bbc", "type": "medio-secundario", "language": "fa"},
    "RFI Persian": {"country": "FR", "region": "Oriente Medio", "publisher": "rfi", "type": "medio-secundario", "language": "fa"},
    "BBC Hindi": {"country": "GB", "region": "Asia-Pacífico", "publisher": "bbc", "type": "medio-secundario", "language": "hi"},
    "NDTV Hindi World": {"country": "IN", "region": "Asia-Pacífico", "publisher": "ndtv", "type": "medio-secundario", "language": "hi"},
}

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
            "espacio aereo", "incursion aerea", "sobrevuelo no autorizado",
            "airspace", "fighter jet",
        ),
        "Si se confirma y se mantiene, puede alterar cálculos de seguridad y las posiciones de los actores implicados; habrá que observar sus respuestas y cualquier cambio operativo.",
    ),
    (
        (
            "mar de china meridional", "mar del sur de china", "mar de china oriental",
            "estrecho de taiwan", "disputa maritima", "zona economica exclusiva",
            "libertad de navegacion", "guardacostas", "zona gris",
        ),
        "Las disputas marítimas pueden afectar soberanía, control de rutas y libertad de navegación; su alcance jurídico y de seguridad requiere confirmar la ubicación, las acciones y las reglas aplicables.",
    ),
    (
        ("energia", "petroleo", "gas", "nuclear", "electricidad", "oleoducto", "ormuz"),
        "Su impacto dependerá de cómo afecte el suministro, las rutas de tránsito o los precios; cambios persistentes podrían modificar dependencias y capacidad de negociación.",
    ),
    (
        (
            "arancel", "comercio", "export", "import", "sancion", "inversion",
            "mercado", "moneda", "deuda", "tierras raras", "mineral critico",
            "minerales criticos", "control de exportacion", "controles de exportacion",
            "politica industrial", "coercion economica", "desacoplamiento",
        ),
        "Las decisiones económicas pueden funcionar como instrumentos de poder estatal, alterar dependencias y repercutir en cadenas de suministro; conviene seguir las medidas concretas y las respuestas de los socios.",
    ),
    (
        (
            "tecnologia", "inteligencia artificial", "semiconductor", "chip", "datos",
            "ciber", "telecomunic", "restriccion tecnologica", "control de exportacion",
        ),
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
    "geopolitic", "orden internacional", "multipolaridad", "multipolar",
    "gobernanza global", "otan", "nato", "brics", "politica exterior", "relaciones exteriores",
    "relaciones internacionales", "diplomaci", "cumbre", "tratado", "sancion", "arancel",
    "comercio internacional", "frontera", "disputa territorial", "ocupacion", "mar rojo",
    "ormuz", "malaca", "ruta maritima", "estrecho", "exportacion", "importacion",
    "visado", "exencion de visado", "patrimonio cultural", "unesco",
    "intercambio cultural", "poder blando", "soft power", "acuerdo de paz",
    "replica fuera", "replica enfrenta", "exportar el modelo",
    "seguridad climatica", "carrera armamentista", "control de armamento",
    "espacio aereo", "violacion del espacio aereo", "incursion aerea",
    "sobrevuelo no autorizado", "airspace", "soberania territorial", "soberania nacional",
    "geopolitics", "foreign policy", "diplomacy", "sanction", "tariff",
    "treaty", "summit", "ceasefire", "sovereignty", "border dispute",
]

STRATEGIC_GEO_KEYWORDS = [
    "guerra", "conflicto armado", "invasion", "ataque transfronterizo", "ataque militar",
    "ofensiva", "misil", "ejercicios militares", "maniobras militares", "operacion militar",
    "ataque", "ocupado", "tropas", "patrulla", "avion de combate", "cazas", "fighter jet",
    "espacio aereo", "incursion aerea", "sobrevuelo no autorizado", "airspace",
    "war", "missile", "troops", "military", "defense", "defence", "conflict",
    "trade", "oil", "energy", "security", "naval", "airstrike", "drone",
    "seguridad regional", "seguridad internacional", "seguridad maritima",
    "acuerdo de seguridad", "cooperacion regional", "defensa regional", "energia", "petroleo",
    "gas", "nuclear", "semiconductor", "chip", "litio", "mineral critico", "cadena de suministro",
    "tecnologia espacial", "estacion espacial", "programa espacial", "espacial",
    "mar de china meridional", "mar del sur de china", "mar de china oriental",
    "estrecho de taiwan", "disputa maritima", "zona economica exclusiva",
    "libertad de navegacion", "guardacostas", "zona gris",
    "control de exportacion", "controles de exportacion", "restricciones de exportacion",
    "restriccion tecnologica", "coercion economica", "presion economica",
    "represalia comercial", "politica industrial", "subsidios industriales",
    "tierras raras", "minerales criticos", "minerales estrategicos",
    "desacoplamiento", "reduccion de riesgos", "derisking",
    "belt and road", "franja y la ruta", "nueva ruta de la seda",
    "corredor estrategico", "puerto estrategico", "inversion en infraestructura",
    "carrera armamentista", "competencia armamentista", "control de armamento",
    "arms race", "arms control", "exportacion de armas", "transferencia de armas",
    "venta de armas", "gasto militar",
    "hambruna", "famine", "inseguridad alimentaria", "crisis alimentaria",
    "crisis humanitaria", "ayuda humanitaria", "refugiados", "desplazamiento transfronterizo",
    "medicamentos esenciales", "acceso a medicamentos", "suministro de medicamentos",
    "diplomacia de vacunas", "embargo de medicamentos", "restricciones a medicamentos",
    "seguridad climatica", "transicion energetica", "agua transfronteriza",
    "derechos humanos", "derecho internacional", "migracion transfronteriza",
]

POLITICAL_CHANGE_KEYWORDS = [
    "gobierno", "coalicion", "eleccion", "presidente", "presidencia", "primer ministro",
    "parlamento", "formar gobierno", "election", "government", "prime minister", "parliament",
]

GOVERNMENT_FORMATION_KEYWORDS = [
    "formacion de gobierno", "formacion del gobierno", "formar gobierno",
    "coalicion de gobierno", "coalicion parlamentaria", "cambio de gobierno",
]

REGION_KEYWORDS = {
    "norteamerica": [
        "estados unidos", "ee. uu.", "washington", "nueva york", "new york",
        "brooklyn", "manhattan", "chicago", "los angeles", "miami", "texas",
        "california", "florida", "canadá", "canada", "ottawa", "toronto",
        "norad", "pentágono", "casa blanca", "reserva federal",
    ],
    "indo-pacifico": [
        "china", "republica popular china", "gobierno chino", "chino", "pekin", "beijing",
        "xi jinping", "taiwán", "taiwan", "taipei", "estrecho de taiwan",
        "mar de china meridional", "mar del sur de china", "mar de china oriental",
        "japón", "japon", "corea", "india", "pacífico", "pacifico", "malaca",
        "filipinas", "australia", "asean", "hong kong",
        "oceania", "indo-pacifico", "aukus", "quad", "islas del pacifico",
        "pacifico sur", "estrecho de malaca", "mar de tasmania",
    ],
    "europa-eurasia": [
        "europa", "ucrania", "rusia", "otan", "bruselas", "alemania", "francia",
        "reino unido", "ártico", "artico", "cáucaso", "kazajistán", "turquía",
        "union europea", "mar negro", "mar baltico", "balcanes", "asia central",
        "escandinavia",
    ],
    "america-latina": [
        "américa latina", "latinoamérica", "méxico", "brasil", "argentina", "chile",
        "colombia", "perú", "venezuela", "panamá", "panama", "guatemala", "esquipulas",
        "mayas", "bolivia", "litio", "mercosur",
        "caribe", "el caribe", "caribeno", "caribena", "celac", "oea",
        "alianza del pacifico", "comunidad andina",
    ],
    "oriente-medio": [
        "oriente medio", "medio oriente", "israel", "gaza", "irán", "iran", "siria",
        "líbano", "arabia saudita", "yemen", "mar rojo", "ormuz", "qatar", "catar",
        "golfo persico", "bab el-mandeb", "estrecho de ormuz", "hormuz", "levante",
    ],
    "africa": [
        "africa", "africano", "africana", "sudafrica", "sudafricano", "nigeria",
        "etiopia", "kenia", "somalia", "sudan", "sudan del sur", "sahel", "mali",
        "niger", "burkina faso", "senegal", "ghana", "republica democratica del congo",
        "congo", "cuerno de africa", "union africana", "ecowas", "sadc",
        "magreb", "africa subsahariana", "africa occidental", "africa oriental",
        "africa austral", "golfo de guinea",
    ],
}

GLOBAL_REGION_SIGNALS = (
    "multipolaridad", "multipolar", "orden internacional", "orden mundial",
    "gobernanza global", "g20", "g7", "brics", "sur global", "global south",
    "reforma del consejo de seguridad", "gobernanza multilateral",
    "naciones unidas", "asamblea general", "consejo de seguridad", "onu",
    "unrwa", "oms", "omc", "fmi", "banco mundial", "corte penal internacional",
)

GEO_CATEGORIES = {
    "Poder y orden internacional": (
        "geopolitic", "orden internacional", "orden mundial", "multipolaridad",
        "multipolar", "hegemonia", "equilibrio de poder", "balance of power",
        "sur global", "global south", "brics", "g20",
    ),
    "Conflicto y seguridad": (
        "seguridad nacional", "conflicto armado", "guerra hibrida", "ciberataque",
        "cyberattack", "terrorismo", "terrorism", "insurgencia", "insurgency",
        "guerra", "invasion", "ataque militar", "misil", "seguridad regional",
        "espacio aereo", "incursion aerea", "airspace", "fighter jet",
    ),
    "Diplomacia y estrategia": (
        "diplomacia", "diplomacy", "estrategia", "strategy", "disuasion",
        "deterrence", "sancion", "sanction", "negociacion", "negotiation",
        "tratado", "cumbre", "alianza", "politica exterior",
    ),
    "Economía política internacional": (
        "geoeconomia", "comercio internacional", "arancel", "tariff", "deuda",
        "energia", "recursos naturales", "natural resources", "tierras raras",
        "minerales criticos", "politica industrial", "control de exportacion",
        "cadena de suministro", "coercion economica",
    ),
    "Tecnología y soberanía": (
        "soberania tecnologica", "technological sovereignty", "semiconductor",
        "inteligencia artificial", "artificial intelligence", "5g", "ciberseguridad",
        "cybersecurity", "control de chips", "control tecnologico",
    ),
    "Medio ambiente y recursos": (
        "seguridad climatica", "climate security", "transicion energetica",
        "energy transition", "mineral critico", "arctic", "artico",
        "seguridad alimentaria", "inseguridad alimentaria", "agua transfronteriza",
    ),
    "Derechos humanos y gobernanza": (
        "derechos humanos", "human rights", "gobernanza global", "global governance",
        "derecho internacional", "derecho humanitario",
    ),
    "Migración y crisis humanitarias": (
        "migracion", "migration", "refugiados", "refugees", "desplazados",
        "hambruna", "famine", "crisis humanitaria", "ayuda humanitaria",
    ),
    "Salud y medicamentos": (
        "salud global", "pandemia", "medicamentos esenciales", "acceso a medicamentos",
        "suministro de medicamentos", "vacunas", "oms", "who",
    ),
    "Armamentos y control de armas": (
        "carrera armamentista", "arms race", "control de armamento", "arms control",
        "exportacion de armas", "arms transfers", "gasto militar", "armamento",
    ),
    "Rutas e infraestructura estratégica": (
        "ruta maritima", "estrecho", "libertad de navegacion", "corredor estrategico",
        "puerto estrategico", "mar de china meridional", "estrecho de taiwan",
        "belt and road", "nueva ruta de la seda",
    ),
}

SOURCE_TYPES = {
    "agencia",
    "cable",
    "medio-primario",
    "medio-secundario",
    "comunicado-oficial",
    "otro",
}

KNOWN_AGENCIES = {
    "reuters": ("Reuters", ("reuters.com", "reuters")),
    "associated press": ("AP", ("apnews.com", "associated press")),
    "afp": ("AFP", ("afp.com", "agence france-presse", "afp")),
    "efe": ("EFE", ("efe.com", "agencia efe")),
    "dpa": ("DPA", ("dpa.com", "dpa international")),
    "xinhua": ("Xinhua", ("xinhuanet.com", "xinhua")),
    "tass": ("TASS", ("tass.com", "tass")),
}

EVENT_ENTITY_ALIASES = {
    "china": (
        "china", "pekín", "pekin", "beijing", "chino", "china's",
        "republica popular china", "xi jinping",
    ),
    "taiwán": ("taiwán", "taiwan", "taipéi", "taipei"),
    "estados unidos": ("estados unidos", "ee. uu.", "eeuu", "washington", "casa blanca"),
    "rusia": ("rusia", "ruso", "moscú", "moscu", "kremlin"),
    "ucrania": ("ucrania", "ucraniano", "kyiv", "kiev"),
    "israel": ("israel", "israelí", "israeli", "tel aviv"),
    "nvidia": ("nvidia", "jensen huang", "huang"),
    "francia": ("francia", "francés", "frances", "parís", "paris"),
    "dinamarca": ("dinamarca", "danés", "danes", "copenhague"),
    "guatemala": ("guatemala", "guatemalteco", "esquipulas"),
    "panamá": ("panamá", "panama", "panameño", "panameno"),
    "japón": ("japón", "japon", "japonés", "japones", "tokio"),
    "india": ("india", "indio", "nueva delhi"),
    "brasil": ("brasil", "brasileño", "brasileña", "brasilia"),
    "sudafrica": ("sudafrica", "sudafricano", "sudafricana", "pretoria"),
    "nigeria": ("nigeria", "nigeriano", "nigeriana", "abuja"),
    "etiopia": ("etiopia", "etiope", "addis abeba"),
    "kenia": ("kenia", "keniano", "keniana", "nairobi"),
    "union europea": ("union europea", "union europe", "comision europea"),
    "iran": ("irán", "iran", "teherán", "teheran"),
    "onu": ("onu", "naciones unidas"),
    "unesco": ("unesco",),
    "otan": ("otan", "nato"),
    "gaza": ("gaza", "gazatí", "gazati"),
    "sudan": ("sudán", "sudan", "sudanés", "sudanes"),
    "nasa": ("nasa",),
    "elon musk": ("elon musk", "musk"),
    "warren buffett": ("warren buffett", "buffett"),
}

ACTOR_DISPLAY_NAMES = {
    "china": "China",
    "taiwán": "Taiwán",
    "estados unidos": "Estados Unidos",
    "rusia": "Rusia",
    "ucrania": "Ucrania",
    "israel": "Israel",
    "francia": "Francia",
    "dinamarca": "Dinamarca",
    "guatemala": "Guatemala",
    "panamá": "Panamá",
    "japón": "Japón",
    "india": "India",
    "iran": "Irán",
    "onu": "ONU",
    "unesco": "UNESCO",
    "otan": "OTAN",
    "gaza": "Gaza",
    "sudan": "Sudán",
    "brasil": "Brasil",
    "sudafrica": "Sudáfrica",
    "nigeria": "Nigeria",
    "etiopia": "Etiopía",
    "kenia": "Kenia",
    "union europea": "Unión Europea",
    "nvidia": "Nvidia",
    "nasa": "NASA",
}

REALIST_SIGNAL_GROUPS = {
    "seguridad, defensa o conflicto": (
        "guerra", "conflicto armado", "militar", "defensa", "misil", "seguridad",
        "disuasion", "patrulla", "ejercicios militares", "ataque",
    ),
    "poder, alianzas o soberanía": (
        "alianza", "soberania", "equilibrio de poder", "influencia", "frontera",
        "disputa territorial", "control estrategico", "disputa maritima",
        "mar de china meridional", "mar de china oriental", "estrecho de taiwan",
        "zona economica exclusiva", "guardacostas",
    ),
    "recursos o dependencias estratégicas": (
        "energia", "petroleo", "gas", "minerales criticos", "litio",
        "tierras raras", "cadena de suministro", "semiconductor", "chip",
        "control de exportaciones", "coercion economica", "politica industrial",
        "desacoplamiento",
    ),
}

LIBERAL_SIGNAL_GROUPS = {
    "instituciones, normas o acuerdos": (
        "onu", "unesco", "tratado", "acuerdo", "derecho internacional",
        "organizacion internacional", "institucion", "norma", "derecho del mar",
        "libertad de navegacion", "arbitraje maritimo", "convencion del mar",
    ),
    "cooperación o diplomacia": (
        "cooperacion", "diplomacia", "negociacion", "cumbre", "dialogo",
        "multilateral", "alianza",
    ),
    "comercio o interdependencia": (
        "comercio", "exportacion", "importacion", "interdependencia",
        "inversion", "cadena de suministro", "restricciones comerciales",
        "acuerdo comercial",
    ),
    "actores no estatales o derechos": (
        "empresa", "multinacional", "opinion publica", "derechos", "organizacion civil",
    ),
}


NON_LATIN_SLUG_LANGS = {"ar", "fa", "hi", "ja", "ko", "ru", "uk", "zh"}


def slugify(text: str) -> str:
    transliterated = transliterate_to_latin(text or "")
    norm = unicodedata.normalize("NFKD", transliterated).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-zA-Z0-9\s-]", "", norm).strip().lower()
    return re.sub(r"[-\s]+", "-", cleaned)[:72].strip("-") or "analisis-geopolitico"


def _build_article_slug(today_str: str, title: str, primary_lang: str) -> str:
    slug_base = slugify(title)
    alpha_count = sum(1 for ch in slug_base if ch.isalpha())
    title_hash = hashlib.sha1(title.encode("utf-8")).hexdigest()

    if primary_lang in NON_LATIN_SLUG_LANGS:
        if slug_base == "analisis-geopolitico" or alpha_count < 5:
            if slug_base != "analisis-geopolitico" and alpha_count >= 1 and len(slug_base) >= 2:
                slug_base = f"{primary_lang}-{slug_base[:36].strip('-')}-{title_hash[:8]}"
            else:
                slug_base = f"{primary_lang}-{title_hash[:10]}"
        else:
            slug_base = f"{primary_lang}-{slug_base[:68].strip('-')}"
    elif slug_base == "analisis-geopolitico" and primary_lang != "es":
        slug_base = f"{primary_lang}-{title_hash[:10]}"
    elif alpha_count < 3:
        slug_base = f"{slug_base[:56].strip('-')}-{title_hash[:8]}"
    return f"{today_str}-{slug_base}"


def strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


PREFIX_KEYWORDS = {
    "geopolitic", "diplomaci", "sancion", "arancel", "export", "import",
    "telecomunic", "negocia", "estrategic", "ciber", "eleccion", "migracion",
    "sanction", "tariff", "negotiation",
}


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()


def _extend_geography_from_taxonomy(taxonomy_path: Path = TAXONOMY_FILE) -> None:
    if not taxonomy_path.exists():
        return
    try:
        taxonomy = json.loads(taxonomy_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    countries_by_region = taxonomy.get("countries_by_region")
    if not isinstance(countries_by_region, dict):
        return

    existing_entity_keys = {
        _normalize_text(key): key for key in EVENT_ENTITY_ALIASES
    }

    for region_key, entries in countries_by_region.items():
        if region_key not in REGION_KEYWORDS or not isinstance(entries, list):
            continue
        existing_region_norms = {
            _normalize_text(kw) for kw in REGION_KEYWORDS[region_key]
        }
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            country_name = str(entry.get("name") or "").strip()
            aliases = [
                str(alias).strip()
                for alias in (entry.get("aliases") or [])
                if str(alias).strip()
            ]
            if not country_name or not aliases:
                continue

            for alias in aliases:
                norm_alias = _normalize_text(alias)
                if norm_alias and norm_alias not in existing_region_norms:
                    REGION_KEYWORDS[region_key].append(alias)
                    existing_region_norms.add(norm_alias)

            norm_name = _normalize_text(country_name)
            canonical_key = existing_entity_keys.get(norm_name, norm_name)
            existing_aliases = list(EVENT_ENTITY_ALIASES.get(canonical_key, ()))
            seen_entity_norms = {_normalize_text(a) for a in existing_aliases}
            for alias in aliases:
                norm_alias = _normalize_text(alias)
                if norm_alias and norm_alias not in seen_entity_norms:
                    existing_aliases.append(alias)
                    seen_entity_norms.add(norm_alias)
            EVENT_ENTITY_ALIASES[canonical_key] = tuple(existing_aliases)
            existing_entity_keys[norm_name] = canonical_key
            ACTOR_DISPLAY_NAMES.setdefault(canonical_key, country_name)


_extend_geography_from_taxonomy()

_ALNUM_TOKEN_RE = re.compile(r"[a-z0-9]+")
_SINGLE_ALNUM_RE = re.compile(r"^[a-z0-9]+$")
_YEAR_TOKEN_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_CUISINE_CHINA_RE = re.compile(r"\b(?:cocina|comida|gastronomia|restaurante|chef|cocinero) chin[oa]\b")


def _keyword_pattern(keyword: str, exact: bool = False) -> str:
    norm_kw = _normalize_text(keyword).strip()
    if not norm_kw:
        return r"(?!)"
    escaped = re.escape(norm_kw)
    if exact:
        return rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    if norm_kw in PREFIX_KEYWORDS:
        return rf"(?<![a-z0-9]){escaped}"
    return rf"(?<![a-z0-9]){escaped}(?:e?s)?(?![a-z0-9])"


@lru_cache(maxsize=4096)
def _compiled_keyword_pattern(keyword: str, exact: bool = False) -> re.Pattern[str]:
    return re.compile(_keyword_pattern(keyword, exact=exact))


def _build_exact_index(
    groups: dict[str, list[str] | tuple[str, ...]],
) -> tuple[dict[str, list[str]], dict[str, list[tuple[str, re.Pattern[str], str]]]]:
    """Indexa alias exactos por token único o primer token para búsqueda O(tokens) 100% equivalente."""
    single_map: dict[str, list[str]] = {}
    multi_map: dict[str, list[tuple[str, re.Pattern[str], str]]] = {}
    for target, aliases in groups.items():
        for alias in aliases:
            norm_kw = _normalize_text(alias).strip()
            if not norm_kw:
                continue
            if _SINGLE_ALNUM_RE.match(norm_kw):
                single_map.setdefault(norm_kw, []).append(target)
            else:
                first_match = _ALNUM_TOKEN_RE.search(norm_kw)
                if not first_match:
                    continue
                first_tok = first_match.group(0)
                multi_map.setdefault(first_tok, []).append(
                    (norm_kw, _compiled_keyword_pattern(alias, exact=True), target)
                )
    return single_map, multi_map


_REGION_SINGLE_INDEX, _REGION_MULTI_INDEX = _build_exact_index(REGION_KEYWORDS)
_ENTITY_SINGLE_INDEX, _ENTITY_MULTI_INDEX = _build_exact_index(EVENT_ENTITY_ALIASES)


def _contains_keyword(normalized_text: str, keyword: str, exact: bool = False) -> bool:
    return _compiled_keyword_pattern(keyword, exact=exact).search(normalized_text) is not None


def _count_keyword(normalized_text: str, keyword: str, exact: bool = False) -> int:
    return len(_compiled_keyword_pattern(keyword, exact=exact).findall(normalized_text))


def _score_regions_normalized(normalized: str) -> dict[str, int]:
    """Cuenta coincidencias exactas por región usando índice por tokens (equivalente al escaneo lineal)."""
    scores = {region: 0 for region in REGION_KEYWORDS}
    word_set = set(_ALNUM_TOKEN_RE.findall(normalized))
    for tok in word_set:
        for region in _REGION_SINGLE_INDEX.get(tok, ()):
            scores[region] += 1
        for _, pattern, region in _REGION_MULTI_INDEX.get(tok, ()):
            if pattern.search(normalized) is not None:
                scores[region] += 1
    return scores


def _has_any_regional_actor(normalized: str) -> bool:
    word_set = set(_ALNUM_TOKEN_RE.findall(normalized))
    for tok in word_set:
        if tok in _REGION_SINGLE_INDEX:
            return True
        for _, pattern, _ in _REGION_MULTI_INDEX.get(tok, ()):
            if pattern.search(normalized) is not None:
                return True
    return False


def _geopolitical_categories(text: str) -> list[str]:
    normalized = _normalize_text(text)
    return [
        category
        for category, keywords in GEO_CATEGORIES.items()
        if any(_contains_keyword(normalized, keyword) for keyword in keywords)
    ]


def classify_region(text: str) -> tuple[str, str]:
    region, _, is_clear = _region_confidence(text)
    if region and is_clear:
        return region, REGIONS[region]["label"]

    normalized = _CUISINE_CHINA_RE.sub(" ", _normalize_text(text))
    scores = _score_regions_normalized(normalized)
    best_region = "europa-eurasia"
    best_score = 0
    for region in REGION_KEYWORDS:
        score = scores[region]
        if score > best_score:
            best_score = score
            best_region = region
    return best_region, REGIONS[best_region]["label"]


@lru_cache(maxsize=8192)
def _region_confidence(text: str) -> tuple[str | None, int, bool]:
    normalized = _CUISINE_CHINA_RE.sub(" ", _normalize_text(text))
    scores = _score_regions_normalized(normalized)
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    has_global_signal = any(
        _contains_keyword(normalized, keyword) for keyword in GLOBAL_REGION_SIGNALS
    )
    if not ranked or ranked[0][1] == 0:
        if has_global_signal:
            return "global", 1, True
        return None, 0, False
    clear = ranked[0][1] > ranked[1][1]
    if not clear:
        if has_global_signal:
            return "global", ranked[0][1], True
        return None, ranked[0][1], False
    return ranked[0][0], ranked[0][1], clear


_NON_GEOPOLITICAL_NOISE_RE = re.compile(
    r"\b(?:"
    r"gas pimienta|taser|departamento de policia|policia municipal|fiscalia de brooklyn|"
    r"metro de nueva york|subte de nueva york|chef chin[oa]|"
    r"tigre de bengala|zoologico|zoo|elefantes? salvajes?|pulpos? se refugian|"
    r"mineros atrapados|derrumbe en (?:una )?mina|festival y concierto|village festival"
    r")\b"
)


@lru_cache(maxsize=8192)
def is_geopolitical(text: str) -> bool:
    normalized = _normalize_text(text)
    has_international_signal = any(
        _contains_keyword(normalized, keyword) for keyword in INTERNATIONAL_GEO_KEYWORDS
    )
    if has_international_signal:
        return True

    if _NON_GEOPOLITICAL_NOISE_RE.search(normalized):
        return False

    has_regional_actor = _has_any_regional_actor(normalized)
    if not has_regional_actor:
        return False

    has_strategic_issue = any(
        _contains_keyword(normalized, keyword) for keyword in STRATEGIC_GEO_KEYWORDS
    )
    if has_strategic_issue:
        return True
    has_political_change = any(
        _contains_keyword(normalized, keyword) for keyword in POLITICAL_CHANGE_KEYWORDS
    )
    if has_political_change:
        return True
    has_business_actor = any(
        _contains_keyword(normalized, keyword)
        for keyword in (
            "ceo", "consejero delegado", "multinacional", "nvidia", "tsmc", "spacex",
            "tesla",
        )
    )
    if not has_business_actor:
        return False
    return any(
        _contains_keyword(normalized, keyword)
        for keyword in (
            "export", "import", "comercio", "sancion", "control de chips", "contrabando",
            "cadena de suministro", "regulacion", "senado", "estrategic", "internacional",
            "china", "taiwan", "mercado global",
        )
    )


_UNICODE_NON_LATIN_RE = re.compile(
    r"[\u0400-\u04ff\u0600-\u06ff\u0900-\u097f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]"
)
_CJK_RUN_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]{2,}")
_UNICODE_WORD_RE = re.compile(r"[\u0400-\u04ff\u0600-\u06ff\u0900-\u097f\uac00-\ud7af]{2,}")

_MULTILINGUAL_GEO_SIGNALS: dict[str, tuple[str, ...]] = {
    "fr": (
        "geopolitique", "diplomatie", "sanctions", "otan", "onu", "union europeenne",
        "gouvernement", "premier ministre", "president", "parlement", "elections",
        "guerre", "armee", "militaire", "nucleaire", "missile", "cessez-le-feu",
        "frontiere", "sommet", "traite", "droits de douane", "commerce", "crise",
        "israel", "gaza", "ukraine", "russie", "chine", "iran", "etats-unis", "afrique",
    ),
    "de": (
        "geopolitik", "diplomatie", "sanktionen", "nato", "uno", "europaische union",
        "regierung", "ministerprasident", "kanzler", "prasident", "parlament", "wahl",
        "krieg", "militar", "armee", "atom", "rakete", "waffenstillstand", "grenze",
        "gipfel", "abkommen", "zolle", "handel", "aussenpolitik", "sicherheit",
        "israel", "gaza", "ukraine", "russland", "china", "iran", "usa",
    ),
    "pt": (
        "geopolitica", "diplomacia", "sancoes", "otan", "onu", "uniao europeia",
        "governo", "primeiro-ministro", "presidente", "parlamento", "eleicoes",
        "guerra", "militar", "exercito", "nuclear", "missil", "cessar-fogo",
        "fronteira", "cupula", "acordo", "tarifas", "comercio", "crise",
        "israel", "gaza", "ucrania", "russia", "china", "ira", "eua", "estados unidos",
    ),
    "it": (
        "geopolitica", "diplomazia", "sanzioni", "nato", "onu", "unione europea",
        "governo", "primo ministro", "presidente", "parlamento", "elezioni",
        "guerra", "militare", "esercito", "nucleare", "missile", "tregua",
        "confine", "vertice", "accordo", "dazi", "commercio", "crisi",
        "israele", "gaza", "ucraina", "russia", "cina", "iran", "stati uniti",
    ),
    "tr": (
        "jeopolitik", "diplomasi", "yaptirim", "nato", "bm", "avrupa birligi",
        "hukumet", "basbakan", "cumhurbaskani", "parlamento", "secim",
        "savas", "askeri", "ordu", "nukleer", "fuze", "ateskes", "sinir",
        "zirve", "anlasma", "ticaret", "disisleri", "guvenlik",
        "israil", "gazze", "ukrayna", "rusya", "cin", "iran", "abd",
    ),
    "ar": (
        "حرب", "حكومة", "رئيس", "وزراء", "عقوبات", "دبلوماسية", "عسكري", "جيش",
        "نووي", "صاروخ", "هدنة", "حدود", "قمة", "اتفاق", "انتخابات", "برلمان",
        "الأمم المتحدة", "الناتو", "الاتحاد الأوروبي", "أمن", "تجارة", "اقتصاد",
        "إسرائيل", "غزة", "إيران", "أوكرانيا", "روسيا", "الصين", "الولايات المتحدة", "أمريكا",
    ),
    "ru": (
        "война", "правительство", "президент", "премьер", "санкции", "дипломатия",
        "военн", "армия", "ядерн", "ракет", "перемирие", "граница", "саммит",
        "договор", "выборы", "парламент", "оон", "нато", "евросоюз", "безопасн",
        "израиль", "газа", "иран", "украин", "росси", "китай", "сша",
    ),
    "uk": (
        "війна", "уряд", "президент", "прем'єр", "санкції", "дипломатія",
        "військ", "армія", "ядерн", "ракет", "перемир'я", "кордон", "саміт",
        "угода", "вибори", "парламент", "оон", "нато", "єс", "безпек",
        "ізраїль", "газа", "іран", "україн", "росі", "китай", "сша",
    ),
    "zh": (
        "战争", "政府", "总统", "总理", "制裁", "外交", "军事", "军队", "核",
        "导弹", "停火", "边境", "峰会", "协议", "选举", "议会", "联合国", "北约",
        "欧盟", "贸易", "关税", "安全", "地缘", "以色列", "加沙", "伊朗", "乌克兰",
        "俄罗斯", "中国", "美国", "台湾", "日本", "印度",
    ),
    "ja": (
        "戦争", "政府", "大統領", "首相", "制裁", "外交", "軍事", "軍", "核",
        "ミサイル", "停戦", "国境", "首脳", "合意", "選挙", "議会", "国連",
        "貿易", "関税", "安全保障", "イスラエル", "ガザ", "イラン", "ウクライナ",
        "ロシア", "中国", "米国", "アメリカ", "台湾", "韓国", "北朝鮮",
    ),
    "ko": (
        "전쟁", "정부", "대통령", "총리", "제재", "외교", "군사", "군대", "핵",
        "미사일", "휴전", "국경", "정상회담", "합의", "선거", "의회", "유엔", "나토",
        "무역", "관세", "안보", "이스라엘", "가자", "이란", "우크라이나", "러시아",
        "중국", "미국", "대만", "일본", "북한",
    ),
    "fa": (
        "جنگ", "دولت", "رئیس", "نخست‌وزیر", "نخست وزیر", "تحریم", "دیپلماسی",
        "نظامی", "ارتش", "هسته‌ای", "موشک", "آتش‌بس", "مرز", "نشست", "توافق",
        "انتخابات", "پارلمان", "سازمان ملل", "ناتو", "اتحادیه اروپا", "امنیت",
        "اسرائیل", "غزه", "ایران", "اوکراین", "روسیه", "چین", "آمریکا",
    ),
    "hi": (
        "युद्ध", "सरकार", "राष्ट्रपति", "प्रधानमंत्री", "प्रतिबंध", "कूटनीति",
        "सैन्य", "सेना", "परमाणु", "मिसाइल", "युद्धविराम", "सीमा", "शिखर",
        "समझौता", "चुनाव", "संसद", "संयुक्त राष्ट्र", "नाटो", "व्यापार", "सुरक्षा",
        "इज़राइल", "इजराइल", "गाजा", "ईरान", "यूक्रेन", "रूस", "चीन", "अमेरिका", "भारत", "पाकिस्तान",
    ),
}

_MULTILINGUAL_ENTITY_HINTS: dict[str, tuple[str, ...]] = {
    "israel": ("إسرائيل", "اسرائيل", "اسرائیل", "израиль", "ізраїль", "以色列", "イスラエル", "이스라엘", "इज़राइल", "इजराइल"),
    "gaza": ("غزة", "غزه", "газа", "加沙", "ガザ", "가자", "गाजा"),
    "iran": ("إيران", "ایران", "иран", "іран", "伊朗", "イラン", "이란", "ईरान"),
    "rusia": ("روسيا", "روسیه", "росси", "росі", "俄罗斯", "ロシア", "러시아", "रूस"),
    "ucrania": ("أوكرانيا", "اوکراین", "украин", "україн", "乌克兰", "ウクライナ", "우크라이나", "यूक्रेन"),
    "china": ("الصين", "چین", "китай", "кита", "中国", "중국", "चीन"),
    "estados unidos": ("الولايات المتحدة", "أمريكا", "آمریکا", "сша", "美国", "米国", "アメリカ", "미국", "अमेरिका"),
    "taiwan": ("تايوان", "تایوان", "тайван", "台湾", "대만", "ताइवान"),
    "union europea": ("الاتحاد الأوروبي", "اتحادیه اروپا", "евросоюз", "євросоюз", "欧盟", "欧州連合", "유럽연합"),
    "otan": ("الناتو", "ناتو", "нато", "北约", "나토", "नाटो"),
    "onu": ("الأمم المتحدة", "سازمان ملل", "оон", "联合国", "国連", "유엔", "संयुक्त राष्ट्र"),
    "india": ("الهند", "هند", "инди", "індій", "印度", "インド", "인도", "भारत"),
    "pakistan": ("باكستان", "پاکستان", "пакистан", "巴基斯坦", "パキスタン", "파키스탄", "पाकिस्तान"),
    "japon": ("اليابان", "ژاپن", "япон", "日本", "일본", "जापान"),
    "corea del sur": ("كوريا الجنوبية", "کره جنوبی", "южн", "韩国", "韓国", "한국"),
    "corea del norte": ("كوريا الشمالية", "کره شمالی", "кндр", "朝鲜", "北朝鮮", "북한"),
    "turquia": ("تركيا", "ترکیه", "турци", "туречч", "土耳其", "トルコ", "튀르키예"),
    "arabia saudita": ("السعودية", "عربستان", "саудов", "沙特", "サウジアラビア", "사우디"),
    "siria": ("سوريا", "سوریه", "сири", "сирі", "叙利亚", "シリア", "시리아"),
    "libano": ("لبنان", "ливан", "ліван", "黎巴嫩", "レバノン", "레바논"),
    "yemen": ("اليمن", "یمن", "йемен", "ємен", "也门", "イエメン", "예멘"),
    "francia": ("فرنسا", "فرانسه", "франц", "法国", "フランス", "프랑스", "फ्रांस"),
    "alemania": ("ألمانيا", "آلمان", "герман", "німечч", "德国", "ドイツ", "독일", "जर्मनी"),
    "reino unido": ("بريطانيا", "بریتانیا", "великобритан", "британ", "英国", "イギリス", "영국", "ब्रिटेन"),
    "canada": ("كندا", "کانادا", "канад", "加拿大", "カナダ", "캐나다", "कनाडा"),
    "venezuela": ("فنزويلا", "ونزوئلا", "венесуэл", "委内瑞拉", "ベネズエラ", "베네수엘라"),
    "brasil": ("البرازيل", "برزیل", "бразил", "巴西", "ブラジル", "브라질"),
}

_CANONICAL_ENTITY_TO_REGION: dict[str, str] = {
    "israel": "oriente-medio",
    "gaza": "oriente-medio",
    "iran": "oriente-medio",
    "arabia saudita": "oriente-medio",
    "siria": "oriente-medio",
    "libano": "oriente-medio",
    "yemen": "oriente-medio",
    "rusia": "europa-eurasia",
    "ucrania": "europa-eurasia",
    "union europea": "europa-eurasia",
    "otan": "europa-eurasia",
    "turquia": "europa-eurasia",
    "francia": "europa-eurasia",
    "alemania": "europa-eurasia",
    "reino unido": "europa-eurasia",
    "china": "indo-pacifico",
    "taiwan": "indo-pacifico",
    "india": "indo-pacifico",
    "pakistan": "indo-pacifico",
    "japon": "indo-pacifico",
    "corea del sur": "indo-pacifico",
    "corea del norte": "indo-pacifico",
    "estados unidos": "norteamerica",
    "canada": "norteamerica",
    "venezuela": "america-latina",
    "brasil": "america-latina",
    "onu": "global",
}


def _is_geopolitical_for_language(text: str, language: str) -> bool:
    """Evalúa relevancia geopolítica manteniendo intacto el filtro ES/EN y soportando idiomas adicionales."""
    if is_geopolitical(text):
        return True
    lang = normalize_lang_code(language)
    if lang in {"es", "en"}:
        return False
    signals = _MULTILINGUAL_GEO_SIGNALS.get(lang)
    if not signals:
        return False
    if _UNICODE_NON_LATIN_RE.search(text):
        lowered = text.lower()
        return any(term in lowered for term in signals)
    normalized = _normalize_text(text)
    return any(_contains_keyword(normalized, term) for term in signals)


def _infer_multilingual_region(text: str) -> str | None:
    """Infiere región temática para textos en alfabetos no latinos usando entidades clave."""
    entities = [
        e for e in _extract_event_entities_cached(text)
        if not e.startswith("year:") and e in _CANONICAL_ENTITY_TO_REGION
    ]
    if not entities:
        return None
    counts: dict[str, int] = {}
    for entity in entities:
        region = _CANONICAL_ENTITY_TO_REGION[entity]
        counts[region] = counts.get(region, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: item[1], reverse=True)
    if len(ranked) == 1 or ranked[0][1] > ranked[1][1]:
        return ranked[0][0]
    return "global"


def _story_text(story: dict) -> str:
    description = story.get("description") or story.get("original_excerpt") or ""
    if not description:
        raw_excerpt = str(story.get("excerpt") or "")
        if not raw_excerpt.lower().startswith("lectura editorial de los reportes enlazados"):
            description = raw_excerpt
    return f"{story.get('title', '')} {description}".strip()


@lru_cache(maxsize=8192)
def _story_tokens_cached(text: str) -> frozenset[str]:
    normalized = _normalize_text(text)
    tokens = {
        token for token in re.findall(r"[a-z0-9]{3,}", normalized)
        if token not in MATCH_STOP_WORDS and not token.isdigit()
    }
    if _UNICODE_NON_LATIN_RE.search(text):
        lowered = text.lower()
        tokens.update(_UNICODE_WORD_RE.findall(lowered))
        for run in _CJK_RUN_RE.findall(lowered):
            for idx in range(len(run) - 1):
                tokens.add(run[idx : idx + 2])
    return frozenset(tokens)


def _story_tokens(text: str) -> set[str]:
    return set(_story_tokens_cached(text))


@lru_cache(maxsize=8192)
def _extract_event_entities_cached(text: str) -> frozenset[str]:
    normalized = _CUISINE_CHINA_RE.sub(" ", _normalize_text(text))
    entities: set[str] = set()
    word_set = set(_ALNUM_TOKEN_RE.findall(normalized))
    for tok in word_set:
        for canonical in _ENTITY_SINGLE_INDEX.get(tok, ()):
            entities.add(canonical)
        for _, pattern, canonical in _ENTITY_MULTI_INDEX.get(tok, ()):
            if canonical not in entities and pattern.search(normalized) is not None:
                entities.add(canonical)
    if _UNICODE_NON_LATIN_RE.search(text):
        lowered = text.lower()
        for canonical, variants in _MULTILINGUAL_ENTITY_HINTS.items():
            if canonical not in entities and any(variant in lowered for variant in variants):
                entities.add(canonical)
    entities.update(f"year:{year}" for year in _YEAR_TOKEN_RE.findall(normalized))
    return frozenset(entities)


def _extract_event_entities(text: str) -> set[str]:
    return set(_extract_event_entities_cached(text))


def _extract_key_actors(text: str) -> list[str]:
    actors = {
        ACTOR_DISPLAY_NAMES.get(entity, entity.title())
        for entity in _extract_event_entities_cached(text)
        if not entity.startswith("year:")
    }
    return sorted(actors)


def _parse_published_at(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except (TypeError, ValueError, OverflowError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _datetime_string(value: datetime | None) -> str | None:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if value else None


def _shared_agency(story: dict) -> str:
    explicit = story.get("agenciaCompartida") or story.get("agency_shared")
    if explicit:
        return str(explicit)
    host = (urlparse(story.get("url") or story.get("link") or "").hostname or "").lower()
    material = _normalize_text(
        " ".join(
            str(story.get(field) or "")
            for field in ("source_name", "medio", "name", "title", "description", "link", "url")
        )
    )
    for key, (label, indicators) in KNOWN_AGENCIES.items():
        if any(indicator in host or indicator in material for indicator in indicators):
            return label
    return ""


def _source_origin(story: dict) -> str:
    agency = _shared_agency(story)
    if agency:
        return f"agency:{_normalize_text(agency)}"
    explicit_origin = story.get("origen_informativo") or story.get("origin_id")
    if explicit_origin:
        return str(explicit_origin)
    publisher_id = story.get("publisher_id") or story.get("id_publicador")
    if publisher_id:
        return f"publisher:{publisher_id}"
    url = story.get("url") or story.get("link") or ""
    host = (urlparse(url).hostname or "").lower()
    return f"publisher:{host}" if host else ""


def _same_story(first: dict, second: dict) -> bool:
    first_text = _story_text(first)
    second_text = _story_text(second)
    first_all_entities = _extract_event_entities_cached(first_text)
    second_all_entities = _extract_event_entities_cached(second_text)
    first_dates = {entity for entity in first_all_entities if entity.startswith("year:")}
    second_dates = {entity for entity in second_all_entities if entity.startswith("year:")}
    if first_dates and second_dates and not first_dates.intersection(second_dates):
        return False

    first_title = _story_tokens_cached(first.get("title", ""))
    second_title = _story_tokens_cached(second.get("title", ""))
    shared_title = first_title & second_title
    title_overlap = len(shared_title) / max(1, min(len(first_title), len(second_title)))
    if len(shared_title) >= 2 and title_overlap >= 0.6:
        return True

    shared_entities = {
        entity for entity in (first_all_entities & second_all_entities)
        if not entity.startswith("year:")
    }

    first_terms = _story_tokens_cached(first_text)
    second_terms = _story_tokens_cached(second_text)
    shared_terms = first_terms & second_terms
    min_terms = max(1, min(len(first_terms), len(second_terms)))
    content_overlap = len(shared_terms) / min_terms
    if len(shared_entities) >= 2 and len(shared_terms) >= 3 and content_overlap >= 0.22:
        return True

    same_origin = _source_origin(first) and _source_origin(first) == _source_origin(second)
    if same_origin and shared_entities and len(shared_terms) >= 3 and content_overlap >= 0.18:
        return True

    # Evita falsos duplicados entre textos largos y stubs cortos archivados sin entidades comunes
    if not shared_entities:
        return len(shared_title) >= 2 and title_overlap >= 0.45 and len(shared_terms) >= 4

    return len(shared_title) >= 1 and len(shared_terms) >= 4 and content_overlap >= 0.35


def _group_feed_items(items: list[dict]) -> list[list[dict]]:
    groups: list[list[dict]] = []
    for item in items:
        matching_group = next(
            (group for group in groups if _same_story(item, group[0])),
            None,
        )
        if matching_group is None:
            groups.append([item])
        else:
            matching_group.append(item)
    return groups


def _group_feed_items_by_language(items: list[dict]) -> list[list[dict]]:
    """Agrupa reportes por idioma para permitir contraste temático entre idiomas sin bloquear notas extranjeras."""
    buckets: dict[str, list[dict]] = {}
    for item in items:
        lang = normalize_lang_code(item.get("language"))
        buckets.setdefault(lang, []).append(item)
    groups: list[list[dict]] = []
    for lang_items in buckets.values():
        groups.extend(_group_feed_items(lang_items))
    return groups


def _article_language(article: dict) -> str:
    explicit = article.get("original_language") or article.get("language")
    if explicit:
        return normalize_lang_code(str(explicit))
    return normalize_lang_code(
        detect_item_language(
            str(article.get("title") or ""),
            str(article.get("original_excerpt") or article.get("excerpt") or ""),
        )
    )


def _order_groups_spanish_first(groups: list[list[dict]]) -> list[list[dict]]:
    """Prioriza siempre el español y luego intercala los idiomas de referencia para evitar monopolio de uno solo."""
    spanish_groups: list[list[dict]] = []
    foreign_by_lang: dict[str, list[list[dict]]] = {}
    for group in groups:
        if any(not should_route_to_global(r.get("language")) for r in group):
            spanish_groups.append(group)
        else:
            lang = normalize_lang_code(group[0].get("language"))
            foreign_by_lang.setdefault(lang, []).append(group)

    def _group_rank(group: list[list[dict]] | list[dict]) -> tuple[int, int]:
        return (len({r["source_name"] for r in group}), len(group))

    spanish_groups.sort(key=_group_rank, reverse=True)
    for lang_groups in foreign_by_lang.values():
        lang_groups.sort(key=_group_rank, reverse=True)

    # Round-robin entre idiomas no españoles ordenados por volumen de grupos confirmables
    ordered_langs = sorted(
        foreign_by_lang.keys(),
        key=lambda lang: (
            sum(1 for g in foreign_by_lang[lang] if len({r["source_name"] for r in g}) >= 2),
            len(foreign_by_lang[lang]),
            lang,
        ),
        reverse=True,
    )
    interleaved_foreign: list[list[dict]] = []
    max_depth = max((len(v) for v in foreign_by_lang.values()), default=0)
    for idx in range(max_depth):
        for lang in ordered_langs:
            lang_groups = foreign_by_lang[lang]
            if idx < len(lang_groups):
                interleaved_foreign.append(lang_groups[idx])

    return spanish_groups + interleaved_foreign


def _source_record(report: dict) -> dict:
    url = report.get("url") or report.get("link") or ""
    host = (urlparse(url).hostname or "").lower()
    agency = _shared_agency(report)
    source_type = report.get("source_type")
    if not source_type:
        if agency:
            source_type = "agencia" if host else "cable"
        elif host.endswith((".gov", ".gov.uk", ".un.org")) or host in {
            "europa.eu", "www.europa.eu",
        }:
            source_type = "comunicado-oficial"
        else:
            source_type = "medio-secundario"
    return {
        "url": url,
        "medio": report.get("source_name") or report.get("medio") or report.get("name") or "Medio no identificado",
        "pais_fuente": report.get("source_country"),
        "region_fuente": report.get("source_region"),
        "id_publicador": report.get("publisher_id") or "",
        "fecha_publicacion": _datetime_string(report.get("published_at")),
        "titular": report.get("title", ""),
        "tipo": source_type,
        "agenciaCompartida": agency or "",
        "origen_informativo": _source_origin(report),
        "independiente": False,
        "independenciaVerificada": False,
    }


def _article_sources(article: dict) -> list[dict]:
    sources = []
    for source in article.get("sources", []):
        if not isinstance(source, dict):
            continue
        url = source.get("url", "")
        name = source.get("medio") or source.get("name") or "Medio no identificado"
        sources.append({
            "url": url,
            "medio": name,
            "pais_fuente": source.get("pais_fuente"),
            "region_fuente": source.get("region_fuente"),
            "id_publicador": source.get("id_publicador") or "",
            "fecha_publicacion": source.get("fecha_publicacion"),
            "titular": source.get("titular") or source.get("title") or "",
            "tipo": source.get("tipo") or "medio-secundario",
            "agenciaCompartida": source.get("agenciaCompartida") or "",
            "origen_informativo": source.get("origen_informativo") or "",
            "independiente": source.get("independiente") is True,
            "independenciaVerificada": source.get("independenciaVerificada") is True,
        })
    if not any(source.get("url") for source in sources) and article.get("source_url"):
        sources.append({
            "url": article["source_url"],
            "medio": article.get("source_name") or "Medio no identificado",
            "pais_fuente": None,
            "region_fuente": None,
            "id_publicador": "",
            "fecha_publicacion": None,
            "titular": article.get("title", ""),
            "tipo": "medio-secundario",
            "agenciaCompartida": "",
            "origen_informativo": "",
            "independiente": False,
            "independenciaVerificada": False,
        })
    return sources


def _corroboration_status(sources: list[dict]) -> tuple[str, str]:
    linked = [source for source in sources if source.get("url")]
    if not linked:
        return "sin_fuente_enlazada", "Sin fuente enlazada verificable."
    if len(linked) == 1:
        return "fuente_unica", "Fuente única; no hay corroboración independiente registrada."

    origins = {
        _source_origin({
            "url": source.get("url", ""),
            "medio": source.get("medio", ""),
            "agenciaCompartida": source.get("agenciaCompartida", ""),
            "id_publicador": source.get("id_publicador", ""),
            "origen_informativo": source.get("origen_informativo", ""),
        })
        for source in linked
    }
    origins.discard("")
    agencies = {source.get("agenciaCompartida") for source in linked if source.get("agenciaCompartida")}
    if len(origins) == 1:
        return (
            "multiples_enlaces_mismo_origen",
            "Múltiples enlaces del mismo medio u origen identificado; no cuentan como corroboración independiente.",
        )
    if all(
        source.get("independiente") is True
        and source.get("independenciaVerificada") is True
        for source in linked
    ) and len(origins) == len(linked):
        return "independiente", "Corroboración independiente registrada por revisión editorial."
    return (
        "independencia_no_verificada",
        "Hay varios enlaces, pero su independencia editorial no está verificada.",
    )


def _assess_group_triangulation(group: list[dict]) -> tuple[bool, str, str]:
    unique_reports = {}
    for report in group:
        publisher_id = report.get("publisher_id") or _source_origin(report)
        if publisher_id:
            unique_reports.setdefault(publisher_id, report)
    reports = list(unique_reports.values())
    if len(reports) < 2:
        return False, "Bajo", "No hay dos publicadores identificables."

    missing_dates = any(not report.get("published_at") for report in reports)
    saw_close_pair = False
    for index, first in enumerate(reports):
        first_date = first.get("published_at")
        if not isinstance(first_date, datetime):
            first_date = _parse_published_at(first_date)
        if not first_date:
            continue
        for second in reports[index + 1:]:
            second_date = second.get("published_at")
            if not isinstance(second_date, datetime):
                second_date = _parse_published_at(second_date)
            if not second_date:
                continue
            if abs((first_date - second_date).total_seconds()) > 48 * 60 * 60:
                continue
            saw_close_pair = True

            first_entities = _extract_event_entities(_story_text(first))
            second_entities = _extract_event_entities(_story_text(second))
            shared_entities = {
                entity for entity in first_entities & second_entities
                if not entity.startswith("year:")
            }
            types = {first.get("source_type"), second.get("source_type")}
            if (
                "comunicado-oficial" in types
                and "medio-secundario" in types
                and shared_entities
                and _source_origin(first) != _source_origin(second)
                and _same_story(first, second)
            ):
                return (
                    True,
                    "Alto",
                    "Un medio y una fuente oficial pertinente informaron el mismo asunto dentro de 48 horas.",
                )

            first_country = first.get("source_country")
            second_country = second.get("source_country")
            first_origin = _source_origin(first)
            second_origin = _source_origin(second)
            if (
                first_country
                and second_country
                and first_country != second_country
                and first.get("publisher_id") != second.get("publisher_id")
                and first_origin
                and second_origin
                and first_origin != second_origin
            ):
                return (
                    True,
                    "Alto",
                    "Dos publicadores de países distintos y orígenes informativos distintos reportaron el hecho dentro de 48 horas.",
                )

            if (
                first_country
                and first_country == second_country
                and first.get("publisher_id")
                and second.get("publisher_id")
                and first.get("publisher_id") != second.get("publisher_id")
                and first_origin
                and second_origin
                and first_origin != second_origin
            ):
                return (
                    True,
                    "Medio",
                    "Dos publicadores distintos del mismo país informaron el hecho dentro de 48 horas; la independencia requiere revisión editorial.",
                )

    if missing_dates and not saw_close_pair:
        return False, "Bajo", "Faltan fechas verificables; no se puede comprobar la ventana de 48 horas."
    if not saw_close_pair:
        return False, "Bajo", "Las fechas de publicación no coinciden dentro de la ventana de 48 horas."
    return (
        False,
        "Bajo",
        "La cobertura comparte país, publicador u origen, o no se identificó una fuente primaria pertinente.",
    )


def _analysis_lenses(text: str) -> dict[str, str]:
    normalized = _normalize_text(text)

    def matching_topics(groups: dict[str, tuple[str, ...]]) -> list[str]:
        return [
            label
            for label, keywords in groups.items()
            if any(_contains_keyword(normalized, keyword) for keyword in keywords)
        ]

    realist_topics = matching_topics(REALIST_SIGNAL_GROUPS)
    liberal_topics = matching_topics(LIBERAL_SIGNAL_GROUPS)
    if realist_topics:
        realist = (
            f"Los metadatos RSS contienen señales sobre {', '.join(realist_topics)}. "
            "Lente realista: ¿qué actores estatales ven afectados sus intereses o capacidades? "
            "¿Hay evidencia de un cambio en el equilibrio de poder, las alianzas o la seguridad? "
            "Estas preguntas no prueban por sí solas que haya ocurrido tal cambio."
        )
    else:
        realist = "Sin evidencia suficiente para esta lente en los titulares y descripciones RSS disponibles."

    if liberal_topics:
        liberal = (
            f"Los metadatos RSS contienen señales sobre {', '.join(liberal_topics)}. "
            "Lente liberal: ¿qué instituciones, normas, cooperación o interdependencias están implicadas? "
            "¿Qué papel tienen los actores no estatales y los marcos legales? "
            "La mención de estos temas no demuestra por sí sola sus efectos."
        )
    else:
        liberal = "Sin evidencia suficiente para esta lente en los titulares y descripciones RSS disponibles."

    if not realist_topics and not liberal_topics:
        synthesis = (
            "La información RSS disponible no permite contrastar de forma responsable ambas lentes. "
            "No se formula una conclusión sobre sus efectos; hace falta revisar las fuentes completas."
        )
    else:
        topics = sorted(set(realist_topics + liberal_topics))
        synthesis = (
            f"Los metadatos RSS apuntan a {', '.join(topics)}. Las lentes plantean preguntas distintas, "
            "pero la información disponible no demuestra qué mecanismo explica mejor el hecho ni sus "
            "consecuencias. Esta síntesis es una interpretación preliminar, no una verificación independiente."
        )
    return {"realista": realist, "liberal": liberal, "sintesis": synthesis}


def _selection_reason(text: str) -> str:
    normalized = _normalize_text(text)
    categories = []
    selection_groups = (
        ("seguridad y conflictos", ("guerra", "conflicto armado", "militar", "defensa", "misil")),
        ("diplomacia e instituciones", ("diplomacia", "tratado", "onu", "unesco", "cumbre", "acuerdo")),
        (
            "economía y dependencias estratégicas",
            (
                "comercio", "energia", "petroleo", "gas", "chip", "semiconductor",
                "cadena de suministro", "tierras raras", "minerales criticos",
                "control de exportacion", "politica industrial", "coercion economica",
                "belt and road", "franja y la ruta",
            ),
        ),
        (
            "rutas y disputas marítimas",
            (
                "mar de china meridional", "mar de china oriental", "estrecho de taiwan",
                "disputa maritima", "zona economica exclusiva", "libertad de navegacion",
            ),
        ),
        ("influencia transnacional", ("poder blando", "patrimonio cultural", "empresa multinacional", "control de chips")),
        ("impacto humanitario transfronterizo", ("refugiados", "crisis humanitaria", "hambruna", "pandemia")),
    )
    for label, keywords in selection_groups:
        if any(_contains_keyword(normalized, keyword) for keyword in keywords):
            categories.append(label)
    reason = ", ".join(categories) if categories else "relaciones internacionales"
    return (
        f"Se propone para revisión por su posible vínculo con {reason}. "
        "La persona editora debe confirmar la conexión en las fuentes completas antes de aprobarla."
    )


def _geopolitical_analysis(text: str) -> str:
    if not is_geopolitical(text):
        return (
            "Con la información archivada no se identifica una conexión directa con relaciones "
            "internacionales, diplomacia, influencia transnacional o seguridad; por ello no se "
            "formula una conclusión geopolítica."
        )

    normalized = _normalize_text(text)
    has_government_formation = any(
        _contains_keyword(normalized, keyword) for keyword in GOVERNMENT_FORMATION_KEYWORDS
    )
    if has_government_formation:
        region_label = classify_region(text)[1]
        return (
            f"La formación de gobierno en un actor de {region_label} puede reorientar sus prioridades "
            "de política exterior y seguridad regional. Las reseñas RSS no detallan compromisos concretos; "
            "ese posible efecto debe comprobarse en las decisiones posteriores."
        )

    relevant_lenses = [
        (sum(_count_keyword(normalized, keyword) for keyword in keywords), analysis)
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
    sources = _article_sources(article)
    status, explanation = _corroboration_status(sources)
    return f"Corroboración: {status.replace('_', ' ')}. {explanation}"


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


def _distinct_perspectives(group: list[dict]) -> list[dict]:
    unique_reports = []
    seen_sources = set()
    for report in group:
        if report["source_name"] in seen_sources:
            continue
        unique_reports.append(report)
        seen_sources.add(report["source_name"])
    if len(unique_reports) < 2:
        return []

    titles = [_story_tokens(report["title"]) for report in unique_reports[:2]]
    shared = titles[0] & titles[1]
    similarity = len(shared) / max(1, min(len(titles[0]), len(titles[1])))
    if similarity >= 0.6:
        return []
    return [
        {
            "label": f"Perspectiva {chr(ord('A') + index)}",
            "medio": report["source_name"],
            "titular": report["title"],
            "url": report["link"],
        }
        for index, report in enumerate(unique_reports[:2])
    ]


def _article_language(article: dict) -> str:
    explicit = article.get("original_language") or article.get("language")
    if explicit:
        return str(explicit).strip().lower().split("-")[0]
    return detect_item_language(
        str(article.get("title") or ""),
        str(article.get("excerpt") or article.get("description") or ""),
    )


def _article_routed_to_global(article: dict) -> bool:
    return bool(article.get("route_to_global")) or should_route_to_global(_article_language(article))


def _build_story_article(group: list[dict], today_str: str) -> dict:
    # Priorizar reportes en castellano como base de la ficha cuando existan en el grupo
    spanish_reports = [
        report
        for report in group
        if not should_route_to_global(
            report.get("language")
            or detect_item_language(report["title"], report.get("description", ""))
        )
    ]
    primary_pool = spanish_reports or group
    primary = max(primary_pool, key=lambda report: len(report["description"]))
    title = primary["title"]
    primary_lang = (
        primary.get("language")
        or detect_item_language(
            primary["title"],
            primary.get("description", ""),
            feed_hint=FEED_PROFILES.get(primary.get("source_name", ""), {}).get("language"),
        )
    )
    route_to_global = should_route_to_global(primary_lang)
    combined_text = " ".join(
        f"{report['title']} {report['description']}" for report in group
    )
    region, region_label = classify_region(combined_text)

    sources = []
    seen_sources = set()
    for report in group:
        if report["source_name"] not in seen_sources:
            sources.append(_source_record(report))
            seen_sources.add(report["source_name"])

    coverage = (
        f"Los titulares RSS enlazados de {', '.join(source['medio'] for source in sources)} "
        "se agruparon como reportes del mismo acontecimiento. Esta ficha no reproduce sus "
        "descripciones RSS; consulta las fuentes originales para leer el desarrollo completo."
    )
    source_status, source_explanation = _corroboration_status(sources)
    _, triangulation_level, triangulation_explanation = _assess_group_triangulation(group)
    analysis = _analysis_lenses(combined_text)
    published_dates = [
        report["published_at"]
        for report in group
        if isinstance(report.get("published_at"), datetime)
    ]

    body = [
        coverage,
        f"Corroboración: {source_status.replace('_', ' ')}. {source_explanation}",
        f"Triangulación: {triangulation_level}. {triangulation_explanation}",
        f"Relevancia geopolítica: {_geopolitical_analysis(combined_text)} "
        "Es una interpretación preliminar basada en metadatos RSS, no una verificación independiente de los hechos.",
    ]
    slug = _build_article_slug(today_str, title, primary_lang)
    return {
        "id": str(uuid5(NAMESPACE_URL, f"{SITE_URL}/articulos/{slug}")),
        "slug": slug,
        "title": title,
        "original_language": primary_lang,
        "original_title": primary.get("original_title") or title,
        "original_excerpt": primary.get("description") or "",
        "route_to_global": route_to_global,
        "excerpt": (
            "Lectura editorial de los reportes enlazados; separa lo que publican las fuentes, "
            "el análisis geopolítico y los límites de corroboración."
        ),
        "region": region,
        "region_label": region_label,
        "region_principal": region_label,
        "date": today_str,
        "fecha_publicacion": _datetime_string(min(published_dates)) if published_dates else None,
        "resumen_neutral": None,
        "read_time": "3 min",
        "source_name": f"EJE GLOBAL · {' / '.join(source['medio'] for source in sources)}",
        "source_url": sources[0]["url"] if sources else "",
        "sources": sources,
        "coverage_reports": [
            {
                "medio": report["source_name"],
                "titular": report["title"],
                "url": report["link"],
            }
            for report in group
        ],
        "perspectives": _distinct_perspectives(group),
        "corroboration_status": source_status,
        "nivel_triangulacion": triangulation_level,
        "categoria_geopolitica": _geopolitical_categories(combined_text),
        "actores_clave": _extract_key_actors(combined_text),
        "selection_reason": _selection_reason(combined_text),
        "analysis_lenses": analysis,
        "editorial_schema_version": 2,
        "editorial_review_required": True,
        "is_dossier": False,
        "body": body,
    }


def _compute_lookback_window(
    articles: list[dict],
    *,
    now: datetime | None = None,
    override_days: int | None = None,
) -> tuple[int, int, int]:
    """Calcula (dias_sin_actualizar, ventana_rss_dias, max_new_sugerido) según la última fecha publicada."""
    ref_now = now or datetime.now(timezone.utc)
    if override_days is not None:
        missed_days = max(1, min(int(override_days), MAX_LOOKBACK_DAYS))
    else:
        latest_date: date | None = None
        for article in articles:
            raw_date = str(article.get("date") or "").strip()[:10]
            if not raw_date:
                continue
            try:
                parsed_date = date.fromisoformat(raw_date)
            except ValueError:
                continue
            if latest_date is None or parsed_date > latest_date:
                latest_date = parsed_date
        if latest_date is not None:
            missed_days = max(1, (ref_now.date() - latest_date).days)
        else:
            missed_days = 1

    # Suma 2 días de margen para triangulación (48h) con mínimo de 3 días y tope seguro
    lookback_days = min(max(missed_days + 2, DEFAULT_MIN_LOOKBACK_DAYS), MAX_LOOKBACK_DAYS)
    effective_max_new = min(DEFAULT_DAILY_MAX_NEW * max(1, missed_days), MAX_CATCHUP_NEW)
    return missed_days, lookback_days, effective_max_new


def _apply_google_news_window(feed_url: str, lookback_days: int) -> str:
    """Añade filtro temporal when:Xd a feeds de búsqueda de Google News RSS si aún no lo tienen."""
    if lookback_days <= 0:
        return feed_url
    parts = urlsplit(feed_url)
    if parts.netloc.lower() != "news.google.com" or not parts.path.startswith("/rss/search"):
        return feed_url
    params = parse_qsl(parts.query, keep_blank_values=True)
    updated_params: list[tuple[str, str]] = []
    changed = False
    for key, value in params:
        if key == "q" and not re.search(r"\bwhen:\d+[hdmy]\b", value, re.IGNORECASE):
            if " OR " in value:
                value = f"({value}) when:{lookback_days}d"
            else:
                value = f"{value} when:{lookback_days}d"
            changed = True
        updated_params.append((key, value))
    if not changed:
        return feed_url
    new_query = urlencode(updated_params, quote_via=quote_plus, safe=":()")
    return urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))


FEED_BOT_USER_AGENT = "EjeGlobalBot/1.0 (+https://geopolitycs.com)"
FEED_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)
FEED_ACCEPT_HEADER = (
    "application/rss+xml, application/atom+xml, application/xml;q=0.9, "
    "text/xml;q=0.8, */*;q=0.5"
)
BROWSER_FEED_HOSTS = {"www.cbc.ca"}


def _feed_request_headers(feed_url: str) -> dict[str, str]:
    host = (urlparse(feed_url).hostname or "").lower()
    user_agent = (
        FEED_BROWSER_USER_AGENT
        if host in BROWSER_FEED_HOSTS
        else FEED_BOT_USER_AGENT
    )
    return {
        "User-Agent": user_agent,
        "Accept": FEED_ACCEPT_HEADER,
    }


def fetch_rss_news(
    existing_articles: list[dict],
    max_new: int = 4,
    report: dict | None = None,
    lookback_days: int | None = None,
) -> list[dict]:
    run_report = report if report is not None else {}
    run_report.update({
        "feeds_read": [],
        "feed_failures": [],
        "ingested": 0,
        "lookback_days": lookback_days,
        "excluded_stale": [],
        "single_source_groups": [],
        "pending_corroboration": [],
        "excluded_non_geopolitical": [],
        "excluded_region_unclear": [],
        "duplicates_existing": [],
        "duplicate_groups": [],
        "added": [],
        "routed_to_global_non_spanish": [],
    })
    existing_titles = {a["title"].strip().lower() for a in existing_articles}
    existing_slugs = {a["slug"] for a in existing_articles}
    now_utc = datetime.now(timezone.utc)
    today_str = now_utc.strftime("%Y-%m-%d")
    cutoff_dt = (
        now_utc - timedelta(days=lookback_days)
        if lookback_days is not None and lookback_days > 0
        else None
    )
    feed_items: list[dict] = []

    for source_name, raw_feed_url in RSS_FEEDS:
        feed_url = (
            _apply_google_news_window(raw_feed_url, lookback_days)
            if lookback_days is not None and lookback_days > 0
            else raw_feed_url
        )
        try:
            req = urllib.request.Request(
                feed_url,
                headers=_feed_request_headers(feed_url),
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                xml_bytes = resp.read(MAX_FEED_BYTES + 1)
            if len(xml_bytes) > MAX_FEED_BYTES:
                raise ValueError(f"El feed excede el límite de {MAX_FEED_BYTES} bytes.")
            root = ET.fromstring(xml_bytes.lstrip(b"\xef\xbb\xbf \t\r\n"))
        except (urllib.error.URLError, TimeoutError, OSError, ET.ParseError, ValueError) as exc:
            print(f"[WARN] No se pudo leer {source_name} ({feed_url}): {exc}")
            run_report["feed_failures"].append({"medio": source_name, "error": str(exc)})
            continue
        run_report["feeds_read"].append(source_name)

        items = root.findall(".//item")
        for item in items:
            title = strip_html(item.findtext("title", ""))
            desc = strip_html(item.findtext("description", ""))
            link = (item.findtext("link") or "").strip()

            parsed_link = urlparse(link)
            if (
                not title
                or parsed_link.scheme not in {"http", "https"}
                or not parsed_link.netloc
            ):
                continue
            run_report["ingested"] += 1
            if title.lower() in existing_titles:
                run_report["duplicates_existing"].append({
                    "titular": title,
                    "medio": source_name,
                    "motivo": "El titular ya existe en el archivo.",
                })
                continue

            published_at = _parse_published_at(
                item.findtext("pubDate")
                or item.findtext("{http://purl.org/dc/elements/1.1/}date")
            )
            if cutoff_dt is not None and published_at is not None and published_at < cutoff_dt:
                run_report["excluded_stale"].append({
                    "titular": title,
                    "medio": source_name,
                    "fecha_publicacion": _datetime_string(published_at),
                    "motivo": f"Fuera de la ventana temporal ({lookback_days} días).",
                })
                continue

            # Detección de idioma DESPUÉS de ingesta y ANTES de clasificación temática/regional
            feed_profile = FEED_PROFILES.get(source_name, {})
            detected_lang = detect_item_language(
                title,
                desc,
                feed_hint=feed_profile.get("language"),
            )
            route_to_global = should_route_to_global(detected_lang)

            combined = f"{title} {desc}"
            if not _is_geopolitical_for_language(combined, detected_lang):
                run_report["excluded_non_geopolitical"].append({
                    "titular": title,
                    "medio": source_name,
                    "idioma": detected_lang,
                    "motivo": "No se encontró una señal geopolítica suficiente.",
                })
                continue
            region_key, _, region_is_clear = _region_confidence(title)
            if not region_key or not region_is_clear:
                region_key, _, region_is_clear = _region_confidence(combined)
            if not region_key or not region_is_clear:
                if route_to_global:
                    region_key = _infer_multilingual_region(combined) or "global"
                else:
                    run_report["excluded_region_unclear"].append({
                        "titular": title,
                        "medio": source_name,
                        "motivo": "No se pudo asignar una región con suficiente claridad.",
                    })
                    continue

            feed_items.append({
                "title": title,
                "original_title": title,
                "description": desc,
                "link": link,
                "source_name": source_name,
                "language": detected_lang,
                "route_to_global": route_to_global,
                "published_at": published_at,
                "source_country": feed_profile.get("country"),
                "source_region": feed_profile.get("region"),
                "publisher_id": feed_profile.get("publisher", slugify(source_name)),
                "source_type": feed_profile.get("type", "medio-secundario"),
            })

    groups = _group_feed_items_by_language(feed_items)
    run_report["duplicate_groups"] = [
        {
            "titular": group[0]["title"],
            "medios": [item["source_name"] for item in group],
            "eventos_fusionados": len(group),
        }
        for group in groups
        if len(group) > 1
    ]
    # Prioridad editorial absoluta al castellano; después contraste balanceado entre idiomas extranjeros
    groups = _order_groups_spanish_first(groups)

    added: list[dict] = []
    for group in groups:
        if len(added) >= max_new:
            run_report["pending_corroboration"].append({
                "titular": group[0]["title"],
                "medios": [report["source_name"] for report in group],
                "motivo": f"Se alcanzó el máximo de {max_new} fichas para este ciclo; queda para revisión posterior.",
            })
            continue
        group_lang = (
            "es"
            if any(not should_route_to_global(r.get("language")) for r in group)
            else normalize_lang_code(group[0].get("language"))
        )
        # Deduplicación estricta dentro del mismo idioma: si el mismo tema aparece en otros idiomas
        # distintos (p. ej. español + inglés + francés + árabe), todas quedan accesibles para contraste.
        duplicate = next(
            (
                previous
                for previous in existing_articles + added
                if _article_language(previous) == group_lang
                and any(_same_story(report, previous) for report in group)
            ),
            None,
        )
        if duplicate:
            run_report["duplicates_existing"].append({
                "titular": group[0]["title"],
                "medio": ", ".join(sorted({item["source_name"] for item in group})),
                "motivo": f"El evento coincide con la ficha existente «{duplicate['title']}».",
            })
            continue
        if len({report["source_name"] for report in group}) < 2:
            run_report["single_source_groups"].append({
                "titular": group[0]["title"],
                "medio": group[0]["source_name"],
                "motivo": "No se encontró un segundo medio; no se propone para publicación.",
            })
            run_report["pending_corroboration"].append({
                "titular": group[0]["title"],
                "medios": [report["source_name"] for report in group],
                "motivo": "Fuente única; se conserva como candidato para revisión humana y no se publica.",
            })
            continue
        corroborated, level, explanation = _assess_group_triangulation(group)
        if not corroborated:
            run_report["pending_corroboration"].append({
                "titular": group[0]["title"],
                "medios": [report["source_name"] for report in group],
                "nivel_triangulacion": level,
                "motivo": explanation,
            })
            continue
        article = _build_story_article(group, today_str)
        group_titles = " ".join(item["title"] for item in group)
        group_combined = " ".join(f"{item['title']} {item['description']}" for item in group)
        region_key, _, region_is_clear = _region_confidence(group_titles)
        if not region_key or not region_is_clear:
            region_key, _, region_is_clear = _region_confidence(group_combined)
        if not region_key or not region_is_clear:
            if article.get("route_to_global"):
                region_key = _infer_multilingual_region(group_combined) or "global"
            else:
                run_report["excluded_region_unclear"].append({
                    "titular": article["title"],
                    "medio": article["source_name"],
                    "motivo": "La región del grupo no se pudo resolver con claridad.",
                })
                continue
        # Conserva la etiqueta de región original aunque la nota se enrute a Agenda Global
        article["region"] = region_key
        article["region_label"] = REGIONS[region_key]["label"]
        article["region_principal"] = REGIONS[region_key]["label"]

        if article["slug"] in existing_slugs:
            base_slug = article["slug"]
            suffix = article["region"]
            article["slug"] = f"{base_slug}-{suffix}"
            index = 2
            while article["slug"] in existing_slugs:
                article["slug"] = f"{base_slug}-{suffix}-{index}"
                index += 1
            article["id"] = str(uuid5(NAMESPACE_URL, f"{SITE_URL}/articulos/{article['slug']}"))
        added.append(article)
        existing_slugs.add(article["slug"])
        entry_summary = {
            "titular": article["title"],
            "region": article["region_label"],
            "idioma": article["original_language"],
            "enrutado_agenda_global": article["route_to_global"],
            "corroboracion": article["corroboration_status"],
            "nivel_triangulacion": article["nivel_triangulacion"],
            "categorias": article["categoria_geopolitica"],
        }
        run_report["added"].append(entry_summary)
        if article["route_to_global"]:
            run_report["routed_to_global_non_spanish"].append(entry_summary)
    run_report["accepted"] = len(added)
    added_regions = {article["region"] for article in added}
    added_categories = {
        category
        for article in added
        for category in article.get("categoria_geopolitica", [])
    }
    run_report["coverage_gaps"] = {
        "regions": [
            region["label"]
            for key, region in REGIONS.items()
            if key not in added_regions
        ],
        "categories": [
            category
            for category in GEO_CATEGORIES
            if category not in added_categories
        ],
    }
    run_report["key_candidates"] = [
        {
            "titular": article["title"],
            "region": article["region_label"],
            "idioma": article["original_language"],
            "categorias": article["categoria_geopolitica"],
            "justificacion": article["selection_reason"],
        }
        for article in added[:5]
    ]
    return added


def _correct_legacy_regions(articles: list[dict]) -> list[dict]:
    corrections = []
    for article in articles:
        region_key, score, is_clear = _region_confidence(
            f"{article.get('title', '')} {article.get('excerpt', '')}"
        )
        if (
            article.get("region") == "indo-pacifico"
            and region_key == "america-latina"
            and score >= 2
            and is_clear
        ):
            previous = article["region_label"]
            article["region"] = region_key
            article["region_label"] = REGIONS[region_key]["label"]
            article["body"] = [
                paragraph.replace(
                    "sobre acontecimientos estratégicos en Indo-Pacífico",
                    "sobre acontecimientos estratégicos en América Latina",
                )
                for paragraph in article.get("body", [])
            ]
            corrections.append({
                "slug": article["slug"],
                "titular": article["title"],
                "antes": previous,
                "despues": article["region_label"],
                "motivo": (
                    "El titular y el resumen identifican Guatemala y Panamá; "
                    "la mención culinaria a China no es un actor geopolítico."
                ),
            })
    return corrections


def _write_daily_review(today: str, report: dict, corrections: list[dict]) -> Path:
    report_path = ROOT / "borradores" / f"{today}-revision.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)

    def item_reason(item: dict) -> str:
        if item.get("motivo"):
            return str(item["motivo"])
        if item.get("justificacion"):
            return str(item["justificacion"])
        if item.get("eventos_fusionados"):
            return (
                f"{item['eventos_fusionados']} reportes agrupados: "
                f"{', '.join(item.get('medios', []))}."
            )
        if item.get("error"):
            return str(item["error"])
        if item.get("corroboracion"):
            level = item.get("nivel_triangulacion", "sin asignar")
            lang = item.get("idioma", "es")
            dest = "Agenda global (idioma != es)" if item.get("enrutado_agenda_global") else item.get("region", "sin asignar")
            return (
                f"Destino: {dest}; región temática: {item.get('region', 'sin asignar')}; "
                f"idioma: {lang}; triangulación: {level}; corroboración: {item['corroboracion']}."
            )
        if item.get("antes") and item.get("despues"):
            return f"Región corregida: {item['antes']} → {item['despues']}."
        return "Requiere revisión editorial."

    def render_items(items: list[dict], empty: str) -> str:
        if not items:
            return f"- {empty}"
        return "\n".join(
            f"- **{item.get('titular') or item.get('medio') or 'Sin titular'}** — {item_reason(item)}"
            for item in items
        )

    content = f"""# Revisión editorial diaria — {today}

## Resumen

- Feeds consultados correctamente: {len(report.get('feeds_read', []))}/{len(RSS_FEEDS)}.
- Feeds con error: {len(report.get('feed_failures', []))}.
- Ventana temporal RSS aplicada: {f"{report['lookback_days']} días" if report.get('lookback_days') else 'sin límite'}.
- Artículos RSS válidos ingeridos: {report.get('ingested', 0)}.
- Artículos RSS descartados por antigüedad: {len(report.get('excluded_stale', []))}.
- Noticias nuevas propuestas: {len(report.get('added', []))}.
- Candidatos pendientes por falta de corroboración: {len(report.get('pending_corroboration', []))}.
- Grupos de reportes del mismo evento: {len(report.get('duplicate_groups', []))}.
- Grupos con una sola fuente descartados: {len(report.get('single_source_groups', []))}.
- Candidatos sin vínculo geopolítico suficiente: {len(report.get('excluded_non_geopolitical', []))}.
- Candidatos sin región clara: {len(report.get('excluded_region_unclear', []))}.
- Duplicados detectados frente al archivo: {len(report.get('duplicates_existing', []))}.
- Correcciones objetivas de región en fichas existentes: {len(corrections)}.

Los titulares y metadatos RSS se usan para seleccionar candidatos; no se presentan como verificación independiente. Las páginas HTML existentes se conservan, salvo las correcciones objetivas registradas abajo.

## Cobertura y brechas

Regiones sin una noticia aceptada en este ciclo: {', '.join(report.get('coverage_gaps', {}).get('regions', [])) or 'ninguna'}.

Temas sin una noticia aceptada en este ciclo: {', '.join(report.get('coverage_gaps', {}).get('categories', [])) or 'ninguno'}.
La ausencia indica falta de candidatos que superaran los filtros, no ausencia de acontecimientos en esas regiones o temas.

## Cinco notas clave

{render_items(report.get('key_candidates', []), 'No hubo candidatos aceptados para destacar.')}

## Noticias propuestas

{render_items(report.get('added', []), 'No se propusieron noticias nuevas.')}

## Duplicados de evento fusionados entre feeds

{render_items(report.get('duplicate_groups', []), 'No se detectaron grupos repetidos entre feeds.')}

## Candidatos descartados o enviados a revisión

### Fuente única
{render_items(report.get('single_source_groups', []), 'No hubo candidatos de fuente única.')}

### Corroboración pendiente
{render_items(report.get('pending_corroboration', []), 'No hay candidatos pendientes de corroboración.')}

### Sin vínculo geopolítico suficiente
{render_items(report.get('excluded_non_geopolitical', []), 'No se descartaron candidatos por este motivo.')}

### Región no resuelta
{render_items(report.get('excluded_region_unclear', []), 'No hubo candidatos con región ambigua.')}

### Duplicados frente a fichas existentes
{render_items(report.get('duplicates_existing', []), 'No se detectaron duplicados frente al archivo.')}

## Correcciones objetivas de región

{render_items(corrections, 'No se hicieron correcciones objetivas.')}

## Feeds con errores

{render_items(report.get('feed_failures', []), 'Todos los feeds respondieron.')}

## Enlaces de fuentes

El estado HTTP de los enlaces se añade en la validación del workflow. Los enlaces inaccesibles se reportan para revisión y no invalidan por sí solos el build.
"""
    report_path.write_text(content, encoding="utf-8")
    return report_path


def _build_version() -> str:
    return resolve_build_version(ROOT)


def layout_head(
    title: str,
    description: str,
    rel_root: str,
    canonical_path: str,
    og_type: str = "website",
    json_ld: dict | None = None,
) -> str:
    ver = _build_version()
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
  <meta property="og:url" content="{SITE_URL}/{canonical_path.lstrip('/')}" />
  <meta property="og:title" content="{html.escape(title)}" />
  <meta property="og:description" content="{html.escape(description)}" />
  <meta property="og:site_name" content="EJE GLOBAL" />
  <meta name="twitter:card" content="summary" />
  <meta name="twitter:title" content="{html.escape(title)}" />
  <meta name="twitter:description" content="{html.escape(description)}" />
  <link rel="icon" type="image/png" sizes="192x192" href="{rel_root}assets/images/logo-192.png?v={ver}" />
  <link rel="apple-touch-icon" href="{rel_root}assets/images/logo-192.png?v={ver}" />
  <link rel="alternate icon" type="image/svg+xml" href="{rel_root}favicon.svg?v={ver}" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&family=Newsreader:ital,opsz,wght@0,6..72,400;0,6..72,600;0,6..72,700;1,6..72,400&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="{rel_root}styles.css?v={ver}" />{ld_block}
</head>"""


def _format_spanish_date(dt: datetime | None = None) -> str:
    now = dt or datetime.now(timezone.utc)
    return f"{now.day:02d} {SPANISH_MONTHS[now.month]} {now.year}"


def layout_header(rel_root: str, active: str = "") -> str:
    today_label = _format_spanish_date()
    ver = _build_version()
    nav_items = [
        ("inicio", f"{rel_root}index.html?v={ver}", "Portada"),
        ("norteamerica", f"{rel_root}regiones/norteamerica.html?v={ver}", "Norteamérica"),
        ("indo-pacifico", f"{rel_root}regiones/indo-pacifico.html?v={ver}", "Indo-Pacífico"),
        ("europa-eurasia", f"{rel_root}regiones/europa-eurasia.html?v={ver}", "Europa y Eurasia"),
        ("america-latina", f"{rel_root}regiones/america-latina.html?v={ver}", "América Latina"),
        ("oriente-medio", f"{rel_root}regiones/oriente-medio.html?v={ver}", "Oriente Medio"),
        ("africa", f"{rel_root}regiones/africa.html?v={ver}", "África"),
        ("global", f"{rel_root}regiones/global.html?v={ver}", "Agenda global"),
        ("puntos-criticos", f"{rel_root}puntos-criticos.html?v={ver}", "Puntos Críticos"),
        ("dossiers", f"{rel_root}dossiers.html?v={ver}", "Dossiers"),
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
        <a href="{rel_root}index.html?v={ver}" class="brand">
          <img
            src="{rel_root}assets/images/logo.webp?v={ver}"
            alt="Logo de EJE GLOBAL — geopolitycs.com"
            class="brand-logo"
            width="56"
            height="56"
            decoding="async"
          />
          <span class="brand-text">
            <span class="brand-title">EJE GLOBAL</span>
            <span class="brand-sub">Observatorio de Geopolítica y Estrategia Internacional</span>
          </span>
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
    ver = _build_version()
    return f"""  <footer class="site-footer">
    <div class="container footer-grid">
      <div class="footer-links">
        <a href="{rel_root}index.html?v={ver}">Portada</a>
        <a href="{rel_root}puntos-criticos.html?v={ver}">Puntos Críticos</a>
        <a href="{rel_root}dossiers.html?v={ver}">Dossiers</a>
        <a href="{rel_root}guia-editorial.html">Guía editorial</a>
        <a href="{rel_root}guia-editorial.html#correcciones">Correcciones</a>
        <a href="{rel_root}sitemap.xml">Sitemap SEO</a>
      </div>
    </div>
  </footer>
  <script src="{rel_root}app.js?v={ver}"></script>
</body>
</html>"""


def render_card(article: dict, rel_root: str) -> str:
    href = f"{rel_root}articulos/{article['slug']}.html"
    lang = _article_language(article)
    lang_badge = f'\n              <span class="badge-meta">{html.escape(lang.upper())}</span>' if lang != "es" else ""
    categories = article.get("categoria_geopolitica") or []
    topic_badge = f'\n              <span class="badge-meta">{html.escape(categories[0])}</span>' if categories else ""
    return f"""        <article class="editorial-card">
          <div>
            <div class="meta-line">
              <span class="kicker">{html.escape(article['region_label'])}</span>{lang_badge}{topic_badge}
              <span>{html.escape(article['date'])} · {html.escape(article['read_time'])}</span>
            </div>
            <h3><a href="{href}">{html.escape(article['title'])}</a></h3>
            <p>{html.escape(article['excerpt'])}</p>
          </div>
          <a class="card-read" href="{href}">Leer artículo completo →</a>
        </article>"""


def build_index(articles: list[dict]) -> None:
    ver = _build_version()
    spanish_articles = [a for a in articles if not _article_routed_to_global(a)] or articles
    lead = spanish_articles[0]
    briefs = spanish_articles[1:5]
    latest = spanish_articles[5:11] or spanish_articles[1:7]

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
          <a class="btn btn-outline" href="puntos-criticos.html?v={ver}">Explorar puntos críticos</a>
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
          <a class="section-link" href="regiones/indo-pacifico.html?v={ver}">Explorar por regiones →</a>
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
    ver = _build_version()
    REGIONS_DIR.mkdir(parents=True, exist_ok=True)
    for region_key, info in REGIONS.items():
        if region_key == "global":
            region_articles = [
                a for a in articles
                if _article_routed_to_global(a) or a["region"] == "global"
            ]
            region_articles.sort(
                key=lambda a: (
                    a.get("date", ""),
                    1 if not _article_routed_to_global(a) else 0,
                    a.get("fecha_publicacion") or "",
                    a.get("slug", ""),
                ),
                reverse=True,
            )
        else:
            region_articles = [
                a for a in articles
                if not _article_routed_to_global(a) and a["region"] == region_key
            ]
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
        <a href="../index.html?v={ver}">Portada</a> / <span>{html.escape(info['label'])}</span>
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


def build_article_pages(articles: list[dict], refresh_slugs: set[str] | None = None) -> None:
    ARTICLES_DIR.mkdir(parents=True, exist_ok=True)
    refresh_slugs = refresh_slugs or set()
    for article in articles:
        page_path = ARTICLES_DIR / f"{article['slug']}.html"
        if page_path.exists() and article["slug"] not in refresh_slugs:
            continue

        paragraphs = "\n          ".join(f"<p>{html.escape(p)}</p>" for p in article["body"])
        sources = _article_sources(article)
        source_items = []
        for source in sources:
            name = html.escape(source["medio"])
            if source.get("url"):
                name = (
                    f'<a href="{html.escape(source["url"], quote=True)}" target="_blank" '
                    f'rel="noopener noreferrer">{name}</a>'
                )
            details = [html.escape(source["tipo"])]
            if source.get("agenciaCompartida"):
                details.append(f"cable/origen: {html.escape(source['agenciaCompartida'])}")
            source_items.append(f"<li>{name} <span>({'; '.join(details)})</span></li>")

        if source_items:
            source_status, source_explanation = _corroboration_status(sources)
            source_html = f"""
          <aside class="source-box" aria-label="Fuentes y agencias consultadas">
            <h2>Fuentes enlazadas</h2>
            <ul>{''.join(source_items)}</ul>
            <p><strong>Corroboración:</strong> {html.escape(source_status.replace('_', ' '))}. {html.escape(source_explanation)}</p>
          </aside>"""
        elif article.get("source_name"):
            source_html = f"""
          <aside class="source-box" aria-label="Fuentes y agencias consultadas">
            <p><strong>Fuentes y agencias de referencia:</strong> {html.escape(article['source_name'])}</p>
            <p><em>Archivo histórico con trazabilidad limitada: sin URL externa verificable registrada.</em></p>
          </aside>"""
        else:
            source_html = """
          <aside class="source-box" aria-label="Fuentes y agencias consultadas">
            <strong>Sin fuente enlazada verificable en el archivo.</strong>
          </aside>"""

        reports = article.get("coverage_reports", [])
        reports_html = ""
        if reports:
            report_items = "".join(
                f'<li><strong>{html.escape(report["medio"])}</strong>: '
                f'<a href="{html.escape(report["url"], quote=True)}" target="_blank" '
                f'rel="noopener noreferrer">{html.escape(report["titular"])}</a></li>'
                for report in reports
            )
            reports_html = f"""
          <section class="coverage-reports" aria-labelledby="coverage-title">
            <h2 id="coverage-title">Qué reportan las fuentes</h2>
            <p>Se muestran los titulares RSS atribuidos a cada medio; no se reproducen sus descripciones ni se presentan como verificación independiente.</p>
            <ul>{report_items}</ul>
          </section>"""

        perspective_html = ""
        perspectives = article.get("perspectives", [])
        if perspectives:
            perspective_cards = "".join(
                f"""<div class="policy-card">
              <h3>{html.escape(item["label"])} · {html.escape(item["medio"])}</h3>
              <p><a href="{html.escape(item["url"], quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(item["titular"])}</a></p>
            </div>"""
                for item in perspectives
            )
            perspective_html = f"""
          <section class="policy-section" aria-labelledby="perspectives-title">
            <h2 id="perspectives-title">Encuadres en los titulares</h2>
            <div class="policy-grid">{perspective_cards}</div>
            <p>Los titulares permiten comparar encuadres; no bastan para afirmar que los medios sostienen perspectivas editoriales distintas.</p>
          </section>"""

        analysis_html = ""
        lenses = article.get("analysis_lenses")
        if lenses:
            analysis_html = f"""
          <section class="analysis-lenses" aria-labelledby="analysis-lenses-title">
            <h2 id="analysis-lenses-title">Dos lentes de análisis</h2>
            <div class="policy-grid">
              <div class="policy-card"><h3>Lente realista</h3><p>{html.escape(lenses.get("realista", "Sin evidencia suficiente para esta lente."))}</p></div>
              <div class="policy-card"><h3>Lente liberal</h3><p>{html.escape(lenses.get("liberal", "Sin evidencia suficiente para esta lente."))}</p></div>
            </div>
            <div class="policy-note">
              <h3>Síntesis basada en evidencia</h3>
              <p>{html.escape(lenses.get("sintesis", "Sin evidencia suficiente para sintetizar ambas lentes."))}</p>
              <p><strong>Interpretación editorial; no es un hecho verificado.</strong></p>
            </div>
          </section>"""

        selection_reason = ""
        if article.get("selection_reason"):
            selection_reason = (
                f'<p class="selection-reason"><strong>Razón de selección:</strong> '
                f'{html.escape(article["selection_reason"])}</p>'
            )

        citation_sources = [
            {"@type": "CreativeWork", "name": source["medio"], "url": source["url"]}
            for source in sources
            if source.get("url")
        ]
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
            "citation": citation_sources,
            "isBasedOn": [source["url"] for source in sources if source.get("url")],
        }

        editorial_label_html = ""
        if article.get("editorial_schema_version") in {1, 2}:
            editorial_label_html = (
                '<p class="editorial-label"><strong>Reporte e interpretación:</strong> '
                "el contenido automatizado parte de titulares y metadatos RSS; no sustituye "
                "la lectura y verificación de las fuentes completas.</p>"
            )

        ver = _build_version()
        routed_global = _article_routed_to_global(article)
        crumb_region_key = "global" if routed_global else article["region"]
        crumb_region_label = REGIONS["global"]["label"] if routed_global else article["region_label"]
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
            + layout_header("../", crumb_region_key)
            + f"""
  <main class="container">
    <nav class="breadcrumbs" aria-label="Ruta de navegación">
      <a href="../index.html?v={ver}">Portada</a> /
      <a href="../regiones/{crumb_region_key}.html?v={ver}">{html.escape(crumb_region_label)}</a> /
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
          {editorial_label_html}
          {paragraphs}
          {selection_reason}
          {reports_html}
          {perspective_html}
          {analysis_html}
          {source_html}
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
        page_path.write_text(content, encoding="utf-8")


def build_chokepoints_page() -> None:
    ver = _build_version()
    content = (
        layout_head(
            "Puntos Críticos del Comercio y la Energía | EJE GLOBAL",
            "Análisis interactivo de los principales estrechos y canales marítimos: Malaca, Ormuz, Suez y Panamá.",
            "",
            "puntos-criticos.html",
        )
        + "\n"
        + layout_header("", "puntos-criticos")
        + f"""
  <main class="section">
    <div class="container">
      <div class="breadcrumbs">
        <a href="index.html?v={ver}">Portada</a> / <span>Puntos Críticos</span>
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
    ver = _build_version()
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
        <a href="index.html?v={ver}">Portada</a> / <span>Dossiers</span>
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
        ("guia-editorial.html", today, "0.8"),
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


def sync_navigation_chrome(articles: list[dict]) -> int:
    """Sincroniza el bloque <nav class="nav-bar"> y la cabecera .brand en páginas HTML existentes sin tocar su contenido."""
    nav_pattern = re.compile(
        r'<nav class="nav-bar" id="main-nav" aria-label="Secciones principales">.*?</nav>',
        re.DOTALL,
    )
    brand_pattern = re.compile(
        r'<a\s+href="\.\./index\.html(?:\?v=[^"]*)?"\s+class="brand">.*?</a>',
        re.DOTALL,
    )
    updated = 0
    for article in articles:
        page_path = ARTICLES_DIR / f"{article['slug']}.html"
        if not page_path.is_file():
            continue
        original = page_path.read_text(encoding="utf-8")
        active_key = "global" if _article_routed_to_global(article) else article.get("region", "")
        header_html = layout_header("../", active_key)
        nav_match = nav_pattern.search(header_html)
        brand_match = brand_pattern.search(header_html)
        if not nav_match:
            continue
        new_content = nav_pattern.sub(nav_match.group(0), original, count=1)
        if brand_match:
            new_content = brand_pattern.sub(brand_match.group(0), new_content, count=1)
        if new_content != original:
            page_path.write_text(new_content, encoding="utf-8")
            updated += 1
    return updated


def persist_articles_to_archive(
    articles_to_upsert: list[dict],
    *,
    archive_dir: Path | None = None,
    data_file: Path | None = None,
) -> tuple[list[dict], int]:
    """Escribe artículos nuevos/corregidos en archive/events/ y regenera data/articles.json como proyección."""
    store = ArchiveStore(archive_dir or ARCHIVE_ROOT)
    saved = 0
    for item in articles_to_upsert:
        if upsert_event_from_article(item, store=store) is not None:
            saved += 1
    projected = rebuild_articles_projection(store=store, output_path=data_file or DATA_FILE)
    return projected, saved


def _archived_dedup_stubs(archive_dir: Path | None = None) -> list[dict]:
    """Devuelve stubs mínimos de eventos archivados para evitar que RSS los vuelva a ingerir."""
    store = ArchiveStore(archive_dir or ARCHIVE_ROOT)
    if not store.events_dir.exists():
        return []
    stubs: list[dict] = []
    for event in store.load_all_events():
        if event.editorial_status != "archived":
            continue
        stubs.append(
            {
                "slug": event.slug,
                "title": event.headline,
                "date": event.event_date,
                "original_language": event.original_language,
                "route_to_global": event.is_routed_to_global(),
                "source_url": next((s.url for s in event.sources if s.url), ""),
                "sources": [{"url": s.url} for s in event.sources if s.url],
            }
        )
    return stubs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--build-only", action="store_true", help="Reconstruye HTML sin consultar RSS")
    parser.add_argument(
        "--local-preview",
        action="store_true",
        help="Regenera también index.html, regiones/*.html, puntos-criticos.html, dossiers.html y sitemap.xml en local",
    )
    parser.add_argument(
        "--refresh-analysis",
        action="store_true",
        help="Actualiza el análisis editorial de artículos existentes sin consultar RSS",
    )
    parser.add_argument(
        "--sync-nav",
        action="store_true",
        help="Sincroniza la barra de navegación en páginas HTML históricas sin modificar su contenido",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="Días hacia atrás para la ventana temporal RSS (por defecto se calcula desde la última actualización)",
    )
    parser.add_argument(
        "--max-new",
        type=int,
        default=None,
        help="Máximo de fichas nuevas en este ciclo (por defecto se escala según días sin actualizar)",
    )
    args = parser.parse_args()

    articles = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    report: dict = {}
    region_corrections = []
    refresh_slugs = set()

    if args.refresh_analysis:
        articles = [_refresh_article_analysis(article) for article in articles]
        refresh_slugs = {article["slug"] for article in articles}
        articles, saved = persist_articles_to_archive(articles)
        print(f"[OK] Se actualizó el análisis de {len(articles)} artículos ({saved} persistidos en archive/events/).")
    elif not args.build_only:
        region_corrections = _correct_legacy_regions(articles)
        refresh_slugs = {item["slug"] for item in region_corrections}
        dedup_corpus = articles + _archived_dedup_stubs()
        missed_days, lookback_days, auto_max_new = _compute_lookback_window(
            articles,
            override_days=args.days,
        )
        effective_max_new = args.max_new if args.max_new is not None else auto_max_new
        print(
            f"[INFO] Ventana RSS automática: {lookback_days} días "
            f"(días desde última actualización: {missed_days}, tope: {effective_max_new} fichas)."
        )
        new_items = fetch_rss_news(
            dedup_corpus,
            max_new=effective_max_new,
            report=report,
            lookback_days=lookback_days,
        )
        if new_items or region_corrections:
            corrected_slugs = {item["slug"] for item in region_corrections}
            corrected_articles = [a for a in articles if a["slug"] in corrected_slugs]
            articles, saved = persist_articles_to_archive(new_items + corrected_articles)
            print(
                f"[OK] Se agregaron {len(new_items)} noticias nuevas y "
                f"se corrigieron {len(region_corrections)} regiones "
                f"({saved} actualizados en archive/events/, {len(articles)} públicos en data/articles.json)."
            )
        else:
            print("[INFO] No se encontraron noticias nuevas con contraste multifuente o los feeds no respondieron.")

    build_article_pages(articles, refresh_slugs=refresh_slugs)
    if args.sync_nav:
        synced = sync_navigation_chrome(articles)
        print(f"[OK] Navegación sincronizada en {synced} artículos históricos.")

    if args.local_preview or args.build_only:
        build_index(articles)
        build_region_pages(articles)
        build_chokepoints_page()
        build_dossiers_page(articles)
        build_sitemap(articles)
        print(f"[OK] Vista local generada: {len(articles)} artículos + regiones + sitemap.xml")
    else:
        print(
            f"[OK] Ingesta sincronizada con archive/events/: {len(articles)} artículos públicos "
            "(ejecute scripts/build_site.py --dist para compilar el sitio completo)."
        )

    if not args.build_only and not args.refresh_analysis:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        _write_daily_review(today, report, region_corrections)


if __name__ == "__main__":
    raise SystemExit(main())
