# Lotes pendientes de transformación periodística (Gemini sin API) — 2026-12-17

- **Artículos pendientes detectados:** 77
- **Lotes generados (máx. 20 por archivo):** 4
- **Prompt canónico:** [`prompts/transformacion_periodistica_v1.md`](../../prompts/transformacion_periodistica_v1.md)

| Lote | Archivo | Artículos | Rango de fechas |
| --- | --- | ---: | --- |
| `Lote 01` | `lote_01.json` | 20 | `2026-12-17` .. `2026-12-17` |
| `Lote 02` | `lote_02.json` | 20 | `2026-12-17` .. `2026-12-17` |
| `Lote 03` | `lote_03.json` | 20 | `2026-12-17` .. `2026-12-16` |
| `Lote 04` | `lote_04.json` | 17 | `2026-12-16` .. `2026-12-16` |

## Cómo procesarlos sin API ($0)

1. Abre tu sesión de Gemini, pega el prompt de `prompts/transformacion_periodistica_v1.md` y adjunta `lote_01.json` (y sucesivos si hay más de 20).
2. Comparte el enlace de Gemini o guarda el Markdown resultante (por ejemplo `borradores/lote_01_gemini.md`).
3. Aplica y valida el lote con Etapa 9:

```bash
python scripts/apply_gemini_markdown.py borradores/lote_01_gemini.md --batch-label "Lote 1"
python scripts/validate_editorial.py
python scripts/build_site.py --dist
```
