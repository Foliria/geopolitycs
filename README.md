# EJE GLOBAL — Observatorio de Geopolítica y Estrategia Internacional

Sitio web estático multipágina en **HTML5, CSS3 y JavaScript puro**, compilado con **Jinja2 + SQLite/FTS5** desde un archivo estructurado inmutable (`archive/`), con diseño editorial claro/oscuro, SEO técnico completo y flujo editorial automatizado con revisión humana mediante **GitHub Actions** y **GitHub Pages** (`https://geopolitycs.com`).

## Arquitectura Multipágina y Archivo

- `archive/events/` (y `archive/dossiers/`, `archive/infrastructures/`): fuente de verdad inmutable en JSON con trazabilidad, idiomas, fuentes y registros `CorrectionLog`.
- `data/articles.json`: proyección derivada sincronizada 1:1 con los eventos publicados de `archive/events/`.
- `templates/` + `eje_global/`: plantillas Jinja2, detector/transliterador multilingüe (`eje_global/ai/language.py`), índice SQLite+FTS5 y motor de renderizado (`SiteRenderer`).
- `index.html`: Portada editorial en castellano con nota principal, despachos recientes y panorama por regiones.
- `regiones/*.html`: Páginas dedicadas e indexables por región (Norteamérica, Indo-Pacífico, Europa y Eurasia, América Latina, Oriente Medio, África y Agenda global, donde además se enrutan las notas en idiomas distintos del español para contraste).
- `articulos/*.html`: Cada noticia o análisis tiene su propia página HTML con `<title>`, `<meta description>`, `<link rel="canonical">`, OpenGraph (`og:image`), Twitter Card (`summary_large_image`) y datos estructurados `NewsArticle` (JSON-LD).
- `puntos-criticos.html`, `dossiers.html`, `guia-editorial.html` y `404.html`: Secciones independientes y página de error personalizada.
- `favicon.svg`, `og-image.png`, `assets/images/articles/*.webp`, `sitemap.xml` y `robots.txt`: Activos de marca, imágenes locales WebP (CC0 / Dominio Público) y SEO validados automáticamente para buscadores.

## Automatización diaria de noticias

El workflow `.github/workflows/daily-geopolitics.yml` está programado a las `10:17 UTC` (**05:17 AM en Colombia, UTC-5**, fuera del minuto `:00` para reducir retrasos de cola en GitHub Actions) y también puede lanzarse manualmente desde **Actions → Run workflow**:

1. Ejecuta la suite de pruebas unitarias (`tests/`) y validaciones editoriales.
2. Lee **93 feeds RSS en HTTPS** distribuidos en **15 idiomas** (incluidos 28 en español y 30 en inglés, además de francés, alemán, portugués, italiano, árabe, ruso, ucraniano, chino, japonés, coreano, turco, persa e hindi) configurados en `scripts/update_news.py` (`RSS_FEEDS` y `FEED_PROFILES`), con límite de 2 MB por feed y ventana temporal adaptativa (mínimo 3 días, hasta 14 días en recuperación).
3. Usa señales temáticas y regionales con coincidencia por límites de palabra para encontrar candidatos. La triangulación es **alta** con dos publicadores de países y orígenes distintos dentro de 48 horas, o un medio y una fuente oficial pertinente. También admite triangulación **media** cuando dos publicadores distintos del mismo país informan dentro de 48 horas y no se detecta un cable compartido; la ficha queda marcada para revisión humana. Si faltan fechas, país/origen identificable o hay una sola fuente o cable compartido, el caso queda pendiente.
4. Aplica un máximo técnico de **45 noticias por ciclo diario** (hasta **100** en recuperación tras varios días sin fusión), priorizando el castellano y generando slugs transliterados para alfabetos no latinos.
5. Sincroniza `archive/events/` y `data/articles.json`, genera páginas solo para artículos nuevos, valida enlaces y emite advertencias no bloqueantes de estilo periodístico (Etapa 9) si quedan borradores RSS pendientes.
6. Exporta automáticamente los borradores pendientes en **lotes JSON de hasta 20 artículos** (`borradores/lotes_gemini/lote_XX.json` + `INDICE.md`) listos para procesarse con tu suscripción de Gemini (**modo sin API, costo $0**) usando [`prompts/transformacion_periodistica_v1.md`](./prompts/transformacion_periodistica_v1.md), compila/verifica `dist/` y abre o actualiza el Pull Request (`borrador-diario`) para revisión humana. No publica ni fusiona automáticamente; GitHub Pages publica después de que una persona aprueba y fusiona el PR en `main`.

> **Comandos locales útiles (sin consultar RSS):**
> - `pip install -r requirements.txt`
> - `python -m unittest discover -s tests -v`
> - `python scripts/validate_editorial.py` (incluye auditoría no bloqueante de prosa periodística; usar `--strict-prose` para exigir cero advertencias)
> - `python scripts/export_pending_editorial_batches.py --batch-size 20 --clean` (genera lotes de 20 borradores RSS pendientes en `borradores/lotes_gemini/`)
> - `python scripts/apply_gemini_markdown.py borradores/lote_01_gemini.md --batch-label "Lote 1"` (valida con Etapa 9, filtra chips `lote_XX.json`, actualiza `archive/events/` con `CorrectionLog` y recompila los HTML afectados)
> - `python scripts/build_site.py --dist` (reconstruye el índice SQLite+FTS5, renderiza las vistas Jinja2, incluida `404.html`, y ensambla el artefacto público limpio `dist/`)
> - `python scripts/validate_archive_sync.py --dist-root dist`
> - `python scripts/validate_navigation_and_routing.py --root dist`

## Pipeline de imágenes CC0 / Dominio Público (WebP)

Las imágenes editoriales de los artículos se almacenan localmente en `assets/images/articles/<slug>.webp` (sin hotlinking externo) y provienen exclusivamente de fuentes con licencias en lista blanca (`CC0`, `Public Domain`, `PD-USGov`, `Pexels`, `Unsplash`, `Pixabay`), como **NASA Earth Observatory**, **DVIDS**, **Wikimedia Commons (CC0/PD)**, **Openverse** o **Natural Earth**.

### Ejemplo de uso de `scripts/ingest_image.py`

```bash
# Desde archivo local (genera WebP <=1200px, calidad 81, sin EXIF e imprime el bloque JSON `image`)
python scripts/ingest_image.py ~/descargas/estrecho-ormuz-nasa.jpg \
  --slug 2026-12-04-estrecho-ormuz \
  --source "NASA Earth Observatory" \
  --license "Public Domain" \
  --alt "Vista satelital del estrecho de Ormuz y el golfo Pérsico" \
  --origin-url "https://earthobservatory.nasa.gov/images/..."

# Opcional: descargar desde URL directa y adjuntar el bloque `image` al evento en archive/events/ + data/articles.json
python scripts/ingest_image.py "https://upload.wikimedia.org/wikipedia/commons/.../mapa.png" \
  --slug 2026-12-04-estrecho-ormuz \
  --source "Wikimedia Commons" \
  --license "CC0" \
  --alt "Mapa del corredor marítimo del estrecho de Ormuz" \
  --update-event \
  --rebuild-html

# Perfilado offline de afinidad (sin red) para afinar reglas en config/image_affinity.json
python scripts/ingest_image.py --profile --slug 2026-12-02-estrecho-ormuz-minas-navales-mercado-energetico

# Búsqueda asistida CC0/PD ordenada por afinidad (Wikimedia Commons + Openverse)
python scripts/ingest_image.py --suggest --slug 2026-12-02-estrecho-ormuz-minas-navales-mercado-energetico
python scripts/ingest_image.py --suggest --search "Strait of Hormuz tanker satellite"

# Selección automática condicionada al umbral editorial (`min_auto_select_score`):
# si ningún candidato supera el umbral, omite la descarga y mantiene el fallback CSS limpio
python scripts/ingest_image.py --auto-select --slug 2026-12-02-estrecho-ormuz-minas-navales-mercado-energetico --update-event
```

### Parametrización de afinidad (`config/image_affinity.json`)

Toda la búsqueda y puntuación por afinidad editorial se ajusta sin tocar código desde `config/image_affinity.json` (validado en CI por `scripts/validate_archive_sync.py`):

- **`enabled_providers` y `allowed_licenses`:** proveedores públicos activos (`wikimedia`, `openverse`) y filtrado estricto a licencias `CC0` / `Public Domain` / `PD-USGov` (descarta automáticamente `CC-BY`, `CC-BY-SA`, `CC-BY-NC` y material con copyright).
- **`quality_gates`:** resolución mínima (`800x450`), relación de aspecto horizontal editorial (`1.15`–`2.60`) y bloqueo de formatos no fotográficos (`.svg`, `.gif`, `.pdf`).
- **`scoring_weights` y `thresholds`:** pesos transparentes (`geography`, `theme`, `actors`, `source_priority`, `technical_quality`) y umbrales separados para sugerencia (`min_suggest_score: 0.35`) y selección automática (`min_auto_select_score: 0.62`).
- **`penalties`:** exclusión dura de ruido editorial (banderas planas, escudos, logos, capturas) y penalización blanda para grabados antiguos o retratos genéricos.
- **`strategic_corridors_and_topics` y `sector_visual_queries`:** expansión bilingüe ES→EN para corredores estratégicos (Ormuz, Suez, Malaca, Panamá, Taiwán, Ártico, litio, semiconductores, ONU, UE) y los 10 sectores de `config/taxonomy.json`.
- Además, `scripts/pr_editorial_summary.py` muestra en cada Pull Request cuántas fichas tienen imagen WebP y propone las consultas sugeridas (`--suggest`) para las fichas sin foto.

Bloque opcional resultante en `archive/events/YYYY/MM/<event_id>.json` (100% retrocompatible con fichas históricas sin imagen):

```json
"image": {
  "path": "assets/images/articles/<slug>.webp",
  "alt": "Descripción concisa de la imagen",
  "source": "NASA Earth Observatory",
  "license": "Public Domain",
  "origin_url": "https://...",
  "width": 1200,
  "height": 675
}
```

- `scripts/build_site.py --dist` copia `assets/` hacia `dist/assets/` (omitiendo `.gitkeep`), renderiza la imagen únicamente si el archivo `.webp` existe localmente (con `width`, `height`, `decoding="async"`, `loading="lazy"` en listados, `?v=<build_version>` y pie de foto de atribución) y mantiene un fallback CSS limpio si el evento no tiene imagen.
- `scripts/validate_archive_sync.py` bloquea el CI si `config/image_affinity.json` es inválido, si falta el archivo `.webp` referenciado, si hay hotlinking externo, si `image.alt` está vacío o si `image.license` está fuera de la lista blanca.

## Publicación segura y mantenimiento en GitHub Pages

1. En **Settings → Pages**, mantén **Source: GitHub Actions** y **Enforce HTTPS** activado para `geopolitycs.com`.
2. Cada fusión en `main` ejecuta `.github/workflows/deploy-pages.yml`, que corre pruebas, valida metadatos, compila el sitio desde `archive/`, ensambla únicamente los archivos públicos en `dist/` (excluyendo `scripts/`, `tests/`, `borradores/`, `data/`, `archive/`, `eje_global/`, `templates/` y `prompts/`) y publica en `geopolitycs.com`.
3. En **Settings → Actions → General → Workflow permissions**, mantén habilitado **Read and write permissions** para que el workflow diario pueda abrir el PR `borrador-diario`.
4. **Higiene del repositorio:** se recomienda activar **Branch Protection** sobre `main` exigiendo Pull Request y aprobación de `@Foliria` (`CODEOWNERS`), activar el borrado automático de ramas tras fusionar PRs (*Automatically delete head branches*) y rotar periódicamente los informes antiguos de `borradores/` si su peso acumulado crece demasiado.

