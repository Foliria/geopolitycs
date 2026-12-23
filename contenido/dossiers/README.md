# Dossiers editoriales (flujo Google Docs / Markdown)

Esta carpeta aloja los borradores y textos fuente de los **Dossiers de lectura profunda** de EJE GLOBAL (`dossiers.html`).

## Cómo escribir un dossier desde Google Docs

1. Crea un documento en tu carpeta de Google Drive usando los mismos campos de [`_plantilla_dossier.md`](./_plantilla_dossier.md):
   - **Título:** titular del dossier.
   - **Subtítulo:** bajada breve (1–2 frases) para la tarjeta y metadatos SEO.
   - **Región:** `norteamerica`, `indo-pacifico`, `europa-eurasia`, `america-latina`, `oriente-medio`, `africa` o `global` (también acepta el nombre en español, p. ej. `Oriente Medio` o `América Latina`).
   - **Estado:**
     - `borrador`: se guarda en el repositorio, pero **no** se publica en el sitio.
     - `publicado`: se compila a `archive/dossiers/`, `archive/events/`, `dossiers.html` y `articulos/<slug>.html`.
     - `archivado`: retira el dossier de la publicación manteniendo su historial inmutable en `archive/events/`.
   - **Fecha:** formato `YYYY-MM-DD`.
   - **Tiempo de lectura:** opcional (si se omite, se calcula automáticamente a 200 palabras/minuto).
   - **Fuentes:** lista con viñetas en formato `Nombre de la fuente | https://...` o enlaces Markdown `[Nombre de la fuente](https://...)`.
   - Separador `---` (o una línea en blanco tras las fuentes) y debajo el cuerpo del dossier con subtítulos (`Título 2` / `##`) y párrafos normales.

2. **Cómo llevarlo al sitio:**
   - **Con Google Docs conectado en Antigravity:** pide *"sincroniza el dossier desde Google Docs"* y el agente lo importará aquí y abrirá el PR listo para aprobar.
   - **O descargándolo manualmente:** en Google Docs ve a **Archivo → Descargar → Markdown (.md)**, guarda el archivo en `contenido/dossiers/<slug>.md` y ejecuta:

```bash
python scripts/sync_dossiers.py
python scripts/build_site.py --dist
```

Los archivos que empiezan por `_` (como `_plantilla_dossier.md`) y este `README.md` siempre se ignoran al compilar.
