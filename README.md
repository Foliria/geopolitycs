# EJE GLOBAL — Observatorio de Geopolítica y Estrategia Internacional

Sitio web estático multipágina en **HTML5, CSS3 y JavaScript puro**, con diseño editorial claro/oscuro, SEO técnico completo y flujo editorial automatizado con revisión humana mediante **GitHub Actions** y **GitHub Pages** (`https://geopolitycs.com`).

## Arquitectura SEO Multipágina

- `index.html`: Portada editorial con nota principal, despachos recientes y cobertura general.
- `regiones/*.html`: Páginas dedicadas e indexables por región (Norteamérica, Indo-Pacífico, Europa y Eurasia, América Latina, Oriente Medio, África y Agenda global).
- `articulos/*.html`: Cada noticia o análisis tiene su propia página HTML con `<title>`, `<meta description>`, `<link rel="canonical">`, OpenGraph y datos estructurados `NewsArticle` (JSON-LD).
- `puntos-criticos.html`, `dossiers.html` y `guia-editorial.html`: Secciones independientes.
- `sitemap.xml` y `robots.txt`: Generados y validados automáticamente para buscadores.

## Automatización diaria de noticias

El workflow `.github/workflows/daily-geopolitics.yml` se ejecuta todos los días a las `11:00 UTC` (06:00 en Colombia) o manualmente desde **Actions**:

1. Ejecuta pruebas unitarias y validaciones editoriales.
2. Lee **42 feeds RSS** globales, regionales y oficiales configurados en `scripts/update_news.py` (`RSS_FEEDS` y `FEED_PROFILES`), con límite de tamaño de respuesta de 2 MB por feed.
3. Usa señales temáticas y regionales con coincidencia por límites de palabra para encontrar candidatos. La triangulación es **alta** con dos publicadores de países y orígenes distintos dentro de 48 horas, o un medio y una fuente oficial pertinente. También admite triangulación **media** cuando dos publicadores distintos del mismo país informan dentro de 48 horas y no se detecta un cable compartido; la ficha queda marcada para revisión humana. Si faltan fechas, país/origen identificable o hay una sola fuente o cable compartido, el caso queda pendiente.
4. Actualiza el archivo sin truncarlo, genera páginas solo para artículos nuevos y reconstruye portada, páginas regionales y `sitemap.xml`.
5. Abre o actualiza un Pull Request (`borrador-diario`) para revisión humana. No publica ni fusiona automáticamente; GitHub Pages publica después de que una persona aprueba y fusiona el PR en `main`.

> **Nota SEO:** El dominio canónico está configurado como `https://geopolitycs.com` en `scripts/update_news.py`. Para reconstruir el sitio localmente sin consultar RSS:
> - `python scripts/update_news.py --build-only`
> - `python scripts/update_news.py --build-only --sync-nav` (sincroniza la barra de navegación en páginas históricas sin alterar su contenido)
> - `python scripts/build_dist.py` (ensambla la carpeta pública limpia `dist/`)

## Publicación segura en GitHub Pages

1. En **Settings → Pages**, selecciona **Source: GitHub Actions**.
2. Cada fusión en `main` ejecuta `.github/workflows/deploy-pages.yml`, que corre pruebas, valida metadatos, ensambla únicamente los archivos públicos en `dist/` (excluyendo `scripts/`, `tests/`, `borradores/` y `data/`) y publica en `geopolitycs.com`.
3. En **Settings → Actions → General → Workflow permissions**, asegúrate de tener habilitado **Read and write permissions** para que el workflow diario pueda abrir el PR `borrador-diario`.
