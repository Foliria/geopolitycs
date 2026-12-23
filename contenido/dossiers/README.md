# Dossiers editoriales (Google Drive + automatización de fases)

Esta carpeta aloja los textos fuente Markdown (`contenido/dossiers/*.md`) y el manifiesto de sincronización (`drive_manifest.json`) de los **Dossiers de lectura profunda** de EJE GLOBAL (`dossiers.html`).

## Estructura en Google Drive

Los dossiers se organizan en la carpeta raíz [**EJE GLOBAL — Dossiers**](https://drive.google.com/drive/folders/16itiv2csE75l3Oo8ac5k_fGw6dbgVCPw) (`config/drive_dossiers.json`), dividida en 3 fases:

| Fase | Carpeta en Drive | Qué ocurre al sincronizar |
| :--- | :--- | :--- |
| **1. `borrador`** | [**Borradores**](https://drive.google.com/drive/folders/1AC0tP0p2FRI2EGocWwAE7DENOYmmC2QR) | Se guarda como respaldo en `contenido/dossiers/<slug>.md`, pero **no** se publica en el sitio. |
| **2. `publicado`** | [**Publicados**](https://drive.google.com/drive/folders/1u21KzVy0dV07qfnOdFLiZkS5Y4Z3sP49) | Pasa la compuerta editorial Etapa 9; si aprueba, se compila a `archive/dossiers/`, `archive/events/`, `data/articles.json`, `dossiers.html` y `articulos/<slug>.html`. |
| **3. `archivado`** | [**Archivados**](https://drive.google.com/drive/folders/1LxU6OzSUEMOzBUeAMFpj0XvCVYnyfnh8) | Retira el dossier del sitio preservando su historial inmutable y `CorrectionLog` en `archive/events/`. |

En la raíz de la carpeta de Drive se encuentra la plantilla lista para duplicar: [**_Plantilla Dossier — EJE GLOBAL**](https://docs.google.com/document/d/1PQ6JBWHfkVcJ0JDtvqVtYJ2oGH5jrP8qbd0Y-aE4JKM/edit) (equivalente a [`_plantilla_dossier.md`](./_plantilla_dossier.md)). Si duplicas o guardas un dossier directamente en la raíz de `EJE GLOBAL — Dossiers`, `sync-drive` también lo detecta y lo clasifica automáticamente en la subcarpeta que corresponda a su campo `Estado:`.

## Campos de cada dossier

- **Título:** titular del dossier.
- **Subtítulo:** bajada breve (1–2 frases) para la tarjeta y metadatos SEO.
- **Región:** `norteamerica`, `indo-pacifico`, `europa-eurasia`, `america-latina`, `oriente-medio`, `africa` o `global` (también acepta el nombre en español, p. ej. `Oriente Medio` o `América Latina`).
- **Estado:** `borrador`, `publicado` o `archivado`.
- **Fecha:** formato `YYYY-MM-DD`.
- **Tiempo de lectura:** opcional (si se omite, se calcula automáticamente a 200 palabras/minuto).
- **Slug:** identificador único para la URL (`articulos/<slug>.html`).
- **Fuentes:** lista con viñetas en formato `Nombre de la fuente | https://...` o enlaces Markdown `[Nombre de la fuente](https://...)`.
- Separador horizontal (`---`) y debajo el cuerpo del dossier con subtítulos (`Título 2` / `##`) y párrafos normales.

## Automatización para pasar un dossier por cada fase

### 1. Flujo conectado con Google Drive (desde Antigravity o CLI)

Puedes trabajar en Google Drive de **dos formas indistintas**:

1. **Moviendo el archivo de carpeta en Drive** (`Borradores` → `Publicados` → `Archivados`), **o**
2. **Cambiando el campo `Estado:` dentro del Google Doc** (`borrador` → `publicado` → `archivado`).

Luego ejecuta la sincronización (o pídele a Antigravity *"sincroniza los dossiers de Drive"* / *"pasa el dossier `<slug>` a la siguiente fase"*):

```bash
# Ver tablero de fases y si cada borrador ya cumple Etapa 9 para publicarse
python scripts/dossier_lifecycle.py status

# Crear un borrador nuevo directamente en Drive (Borradores/) y en el repo
python scripts/dossier_lifecycle.py new \
  --title "Título del dossier" \
  --region "oriente-medio" \
  --subtitle "Bajada breve del dossier."

# Sincronizar las 3 carpetas de Drive, detectar cambios de fase, alinear Drive+Doc y compilar el sitio
python scripts/dossier_lifecycle.py sync-drive

# Pasar un dossier específico automáticamente a la siguiente fase (borrador → publicado → archivado)
# Actualiza Estado: en Google Docs, mueve el archivo en Drive y compila archive/ + HTML
python scripts/dossier_lifecycle.py advance <slug-o-doc-id> --next

# O indicar la fase destino explícitamente (soporta --dry-run para validar antes)
python scripts/dossier_lifecycle.py move <slug-o-doc-id> --to archivado --dry-run
```

### 2. Flujo desde GitHub Actions (sin abrir Drive)

Para dossiers ya presentes en `contenido/dossiers/*.md`, puedes ir en GitHub a **Actions → Automatización de fases de Dossiers (PR de revisión) → Run workflow**:

- Elige `avanzar-siguiente` (o `cambiar-fase` / `sincronizar-locales`), indica el `slug` y ejecuta.
- El workflow valida Etapa 9, ejecuta las pruebas unitarias, compila `dist/`, verifica `archive/` y abre un **Pull Request** con vista editorial legible listo para tu aprobación antes de publicar.

## Reglas de seguridad e inmutabilidad

- **Compuerta Etapa 9 antes de publicar:** ningún dossier puede pasar a `publicado` si le faltan campos obligatorios, tiene menos de 2 párrafos narrativos, URLs inválidas, fugas internas o lenguaje predictivo determinista. Si falla, el documento **no** se mueve a `Publicados` ni se publica.
- **Inmutabilidad del archivo:** un dossier ya `archivado` en `archive/events/` no puede volver a `publicado` con el mismo slug (requiere un slug nuevo). Un dossier ya `publicado` no regresa a `borrador`; para retirarlo se pasa a `archivado`.
- **Conflictos explícitos:** si entre dos sincronizaciones cambiaron a la vez la carpeta en Drive y el campo `Estado:` hacia fases distintas, `sync-drive` detiene ese dossier e informa el conflicto (puedes resolverlo con `--source-of-truth folder` o `--source-of-truth header`).
- Los archivos que empiezan por `_` (como `_plantilla_dossier.md` o `_Plantilla Dossier — EJE GLOBAL`) y este `README.md` siempre se ignoran al sincronizar y compilar.
