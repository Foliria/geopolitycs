# EJE GLOBAL — Portal Editorial de Geopolítica (SEO Multipágina + GitHub Pages)

Sitio web estático multipágina en **HTML5, CSS3 y JavaScript puro**, con diseño editorial claro/oscuro, SEO técnico completo y actualización diaria automatizada mediante **GitHub Actions** y **GitHub Pages** (sin pagar servidor).

## Arquitectura SEO Multipágina

- `index.html`: Portada editorial con nota principal, despachos recientes y cobertura general.
- `regiones/*.html`: Páginas dedicadas e indexables por región (`indo-pacifico.html`, `europa-eurasia.html`, `america-latina.html`, `oriente-medio.html`).
- `articulos/*.html`: Cada noticia o análisis tiene su propia página HTML con `<title>`, `<meta description>`, `<link rel="canonical">`, OpenGraph y datos estructurados `NewsArticle` (JSON-LD).
- `puntos-criticos.html` y `dossiers.html`: Secciones independientes.
- `sitemap.xml` y `robots.txt`: Generados automáticamente para buscadores.

## Automatización diaria de noticias

El workflow `.github/workflows/daily-geopolitics.yml` se ejecuta todos los días a las `11:00 UTC` (o manualmente desde la pestaña **Actions** de GitHub):

1. Ejecuta `python scripts/update_news.py`.
2. Consulta fuentes RSS internacionales (BBC Mundo, DW Español, France 24 Español, ONU Noticias), filtra noticias geopolíticas y las clasifica por región.
3. Crea nuevas páginas HTML en `articulos/`, actualiza `data/articles.json`, reconstruye la portada, las secciones regionales y `sitemap.xml`, y hace `git push` automático a GitHub Pages.

> **Nota SEO:** Antes de publicar, cambia `SITE_URL` en `scripts/update_news.py` por tu URL real de GitHub Pages (por ejemplo `https://tu-usuario.github.io/tu-repo`) y vuelve a ejecutar `python scripts/update_news.py --build-only`.

## Publicación en GitHub Pages

1. Sube esta carpeta a un repositorio en GitHub (`main`).
2. Ve a **Settings → Pages** y selecciona **Deploy from a branch** (`main` / `/root`).
3. En **Settings → Actions → General → Workflow permissions**, asegúrate de tener habilitado **Read and write permissions** para que el bot pueda guardar las noticias diarias.
