# EJE GLOBAL — Portal Editorial de Geopolítica (SEO Multipágina + GitHub Pages)

Sitio web estático multipágina en **HTML5, CSS3 y JavaScript puro**, con diseño editorial claro/oscuro, SEO técnico completo y actualización diaria automatizada mediante **GitHub Actions** y **GitHub Pages** (sin pagar servidor).

## Arquitectura SEO Multipágina

- `index.html`: Portada editorial con nota principal, despachos recientes y cobertura general.
- `regiones/*.html`: Páginas dedicadas e indexables por región, incluidas África y la agenda global.
- `articulos/*.html`: Cada noticia o análisis tiene su propia página HTML con `<title>`, `<meta description>`, `<link rel="canonical">`, OpenGraph y datos estructurados `NewsArticle` (JSON-LD).
- `puntos-criticos.html` y `dossiers.html`: Secciones independientes.
- `sitemap.xml` y `robots.txt`: Generados automáticamente para buscadores.

## Automatización diaria de noticias

El workflow `.github/workflows/daily-geopolitics.yml` se ejecuta todos los días a las `11:00 UTC` (06:00 en Colombia) o manualmente desde **Actions**:

1. Ejecuta pruebas y validaciones editoriales.
2. Lee feeds RSS de BBC Mundo, DW Español, France 24 Español, ONU Noticias y Comunicados, EL PAÍS Internacional, ABC Internacional, The Guardian, The New York Times, Euronews, Defense One, The Moscow Times y Meduza.
3. Usa señales temáticas y regionales para encontrar candidatos. La triangulación es **alta** con dos publicadores de países y orígenes distintos dentro de 48 horas, o un medio y una fuente oficial pertinente. También admite triangulación **media** cuando dos publicadores distintos del mismo país informan dentro de 48 horas y no se detecta un cable compartido; la ficha queda marcada para revisión humana. Si faltan fechas, país/origen identificable o hay una sola fuente o cable compartido, el caso queda pendiente.
4. Actualiza el borrador diario, genera páginas solo para artículos nuevos y reconstruye las páginas de listado y el sitemap.
5. Abre o actualiza un Pull Request para revisión humana. No publica ni fusiona automáticamente; GitHub Pages publica después de que una persona fusiona el PR en `main`.

El informe diario resume el volumen ingerido, las propuestas aceptadas, temas y regiones sin candidatos aceptados y hasta cinco notas destacadas. Los titulares y descripciones RSS son metadatos de selección, no una verificación independiente del contenido; el resumen neutral queda pendiente de consultar el texto completo y requiere revisión humana. Consulta la [guía editorial](https://geopolitycs.com/guia-editorial.html) para conocer las fuentes, el grado de corroboración, las lentes de análisis y la política de correcciones.

> **Nota SEO:** El dominio canónico está configurado como `https://geopolitycs.com` en `scripts/update_news.py`. Si cambias de dominio, actualiza `SITE_URL` y vuelve a ejecutar `python scripts/update_news.py --build-only`.

## Publicación en GitHub Pages

1. Sube esta carpeta a un repositorio en GitHub (`main`).
2. Ve a **Settings → Pages** y selecciona **Deploy from a branch** (`main` / `/root`).
3. En **Settings → Actions → General → Workflow permissions**, asegúrate de tener habilitado **Read and write permissions** para que el bot pueda guardar las noticias diarias.
