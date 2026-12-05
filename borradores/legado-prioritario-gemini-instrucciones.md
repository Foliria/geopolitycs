# Paquete editorial para Gemini (Sin API) — legado-prioritario

- **Batch ID:** `batch_legado-prioritario_78bc2f90`
- **Candidatos sanitizados:** 24
- **Alertas anti-inyección detectadas:** 0
- **Prompt maestro:** `prompts/pipeline_gemini_maestro_v2.md` (`sha256: 4b7524e38d66cb7c...`)

## Cómo ejecutarlo con tu suscripción de Gemini (sin API Key)

1. En tu sesión de Gemini / Antigravity, indícale:
   > *Procesa `legado-prioritario-gemini-batch.json` siguiendo estrictamente `prompts/pipeline_gemini_maestro_v2.md` y guarda el JSON resultante en `borradores/legado-prioritario-gemini-output.json`.*
2. Ejecuta la validación determinista (Etapa 9), archivo (Etapa 11) y compilación (Etapa 10):
   ```bash
   python scripts/ingest_gemini_output.py borradores/legado-prioritario-gemini-output.json --batch borradores/legado-prioritario-gemini-batch.json
   ```
