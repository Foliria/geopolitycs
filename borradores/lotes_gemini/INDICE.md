# Lotes de 20 artículos para transformación periodística en Gemini

Extraídos directamente del archivo estructurado `archive/events/` (`editorial_status == "published"` sin `analysis_versions`, excluyendo los 59 artículos de redacción propia y los 24 archivados).

- **Total de artículos robóticos:** 189
- **Total de archivos:** 10 lotes (9 lotes de 20 + 1 lote de 9)
- **Orden:** del más reciente (`2026-12-12`) al más antiguo (`2026-12-03`), priorizando español primero dentro de cada fecha.

| Lote | Archivo | Artículos | Fechas | Idiomas | Tamaño | Enlace |
|---:|---|---:|---|---|---:|---|
| 1 | `lote_01.json` | 20 | 2026-12-12 | es:17, fr:1, it:1, ar:1 | 70.5 KB | [Ver](https://github.com/Foliria/geopolitycs/blob/tmp/lotes-gemini/borradores/lotes_gemini/lote_01.json) · [Raw](https://raw.githubusercontent.com/Foliria/geopolitycs/tmp/lotes-gemini/borradores/lotes_gemini/lote_01.json) |
| 2 | `lote_02.json` | 20 | 2026-12-12 | en:7, it:3, fr:2, zh:2, uk:1, pt:1, ar:1, ko:1, fa:1, ru:1 | 61.0 KB | [Ver](https://github.com/Foliria/geopolitycs/blob/tmp/lotes-gemini/borradores/lotes_gemini/lote_02.json) · [Raw](https://raw.githubusercontent.com/Foliria/geopolitycs/tmp/lotes-gemini/borradores/lotes_gemini/lote_02.json) |
| 3 | `lote_03.json` | 20 | 2026-12-10 a 2026-12-12 | en:8, pt:3, fa:2, es:2, ru:1, hi:1, it:1, tr:1, de:1 | 61.4 KB | [Ver](https://github.com/Foliria/geopolitycs/blob/tmp/lotes-gemini/borradores/lotes_gemini/lote_03.json) · [Raw](https://raw.githubusercontent.com/Foliria/geopolitycs/tmp/lotes-gemini/borradores/lotes_gemini/lote_03.json) |
| 4 | `lote_04.json` | 20 | 2026-12-10 | es:20 | 76.0 KB | [Ver](https://github.com/Foliria/geopolitycs/blob/tmp/lotes-gemini/borradores/lotes_gemini/lote_04.json) · [Raw](https://raw.githubusercontent.com/Foliria/geopolitycs/tmp/lotes-gemini/borradores/lotes_gemini/lote_04.json) |
| 5 | `lote_05.json` | 20 | 2026-12-10 | en:6, fr:4, pt:3, es:2, ru:2, ar:2, tr:1 | 64.1 KB | [Ver](https://github.com/Foliria/geopolitycs/blob/tmp/lotes-gemini/borradores/lotes_gemini/lote_05.json) · [Raw](https://raw.githubusercontent.com/Foliria/geopolitycs/tmp/lotes-gemini/borradores/lotes_gemini/lote_05.json) |
| 6 | `lote_06.json` | 20 | 2026-12-10 | en:12, it:2, uk:1, ru:1, pt:1, hi:1, fa:1, de:1 | 62.8 KB | [Ver](https://github.com/Foliria/geopolitycs/blob/tmp/lotes-gemini/borradores/lotes_gemini/lote_06.json) · [Raw](https://raw.githubusercontent.com/Foliria/geopolitycs/tmp/lotes-gemini/borradores/lotes_gemini/lote_06.json) |
| 7 | `lote_07.json` | 20 | 2026-12-05 a 2026-12-10 | en:14, es:4, pt:1, de:1 | 66.8 KB | [Ver](https://github.com/Foliria/geopolitycs/blob/tmp/lotes-gemini/borradores/lotes_gemini/lote_07.json) · [Raw](https://raw.githubusercontent.com/Foliria/geopolitycs/tmp/lotes-gemini/borradores/lotes_gemini/lote_07.json) |
| 8 | `lote_08.json` | 20 | 2026-12-05 | en:14, es:6 | 65.5 KB | [Ver](https://github.com/Foliria/geopolitycs/blob/tmp/lotes-gemini/borradores/lotes_gemini/lote_08.json) · [Raw](https://raw.githubusercontent.com/Foliria/geopolitycs/tmp/lotes-gemini/borradores/lotes_gemini/lote_08.json) |
| 9 | `lote_09.json` | 20 | 2026-12-03 a 2026-12-05 | es:13, en:7 | 67.3 KB | [Ver](https://github.com/Foliria/geopolitycs/blob/tmp/lotes-gemini/borradores/lotes_gemini/lote_09.json) · [Raw](https://raw.githubusercontent.com/Foliria/geopolitycs/tmp/lotes-gemini/borradores/lotes_gemini/lote_09.json) |
| 10 | `lote_10.json` | 9 | 2026-12-03 | es:9 | 20.7 KB | [Ver](https://github.com/Foliria/geopolitycs/blob/tmp/lotes-gemini/borradores/lotes_gemini/lote_10.json) · [Raw](https://raw.githubusercontent.com/Foliria/geopolitycs/tmp/lotes-gemini/borradores/lotes_gemini/lote_10.json) |

## Cómo enviarlos a Gemini
1. Descarga un archivo (`lote_01.json`, luego `lote_02.json`, etc.) usando el botón **Download raw file** o el enlace **Raw**.
2. Adjúntalo en tu chat de Gemini junto con el prompt maestro de transformación Markdown.
3. Cuando Gemini genere el `.md` de ese lote, comparte el enlace de Gemini (o el `.md`) en Antigravity para aplicar los cambios en un PR limpio.
