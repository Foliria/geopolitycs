# Política editorial y protocolo de publicación — EJE GLOBAL

La versión pública de esta política está en [`guia-editorial.html`](./guia-editorial.html). Este archivo mantiene las reglas operativas para el equipo y para quienes revisan los Pull Requests.

## Alcance y selección

EJE GLOBAL cubre hechos con un vínculo internacional demostrable: seguridad y conflictos, diplomacia e instituciones; geoeconomía (aranceles, sanciones, controles de exportación, política industrial, minerales críticos y cadenas de suministro); energía y tecnología estratégica; rutas e infraestructura; disputas marítimas; influencia empresarial y diplomacia cultural. El vínculo debe explicarse en cada ficha. Un tema internacional, una persona conocida, un país o una palabra clave no bastan por sí solos.

La cobertura comprende también África y asuntos transregionales. Incluye seguridad alimentaria y hambrunas, salud y acceso a medicamentos, armamentos y carreras de armas cuando exista una conexión internacional demostrable. En el Indo-Pacífico incluye, entre otros asuntos, el estrecho de Taiwán, los mares de China Meridional y Oriental, controles tecnológicos, competencia por minerales críticos, corredores e inversiones estratégicas y relaciones con instituciones regionales. China es un actor relevante dentro de este alcance, no una cuota de publicación: cada candidato debe superar los mismos criterios de relevancia, fuentes y corroboración que los demás.

Se excluyen rumores sin fuente identificable, contenido promocional no rotulado y temas cuyo impacto geopolítico no pueda explicarse con los datos disponibles. La clasificación automática es una propuesta para revisión humana, no un dictamen editorial.

## Fuentes y evidencia

- Priorizar documentos primarios para confirmar acciones, decisiones y declaraciones; atribuir las afirmaciones de las entidades a esas entidades.
- Usar medios y agencias con enlaces directos. Registrar agencia o cable compartido cuando se pueda identificar.
- La triangulación alta requiere dos publicadores de países distintos y orígenes informativos distintos dentro de 48 horas, o un medio y una fuente oficial pertinente dentro de esa ventana.
- Se admite triangulación media si dos publicadores distintos del mismo país informan dentro de 48 horas y no se detecta un cable compartido. La ficha debe conservar la etiqueta de independencia no verificada y requiere revisión humana antes de publicarse.
- Los cables compartidos cuentan como un solo origen; si faltan fechas, país u origen identificable, el candidato queda en el informe y no se propone.
- Esta comprobación de metadatos no verifica los hechos ni la independencia editorial completa. La persona editora debe abrir las fuentes y comprobar que informan el mismo asunto.
- No crear enlaces ni atribuciones para el archivo histórico. Las fichas sin URL verificable permanecen señaladas como limitadas.
- Los titulares y descripciones RSS son pistas de selección; no prueban una afirmación ni sustituyen la consulta del artículo completo.
- Cuando el pipeline automático solo dispone de metadatos RSS, la ficha nace como **borrador pendiente de redacción periodística** (`resumen_neutral: null`) y se agrupa automáticamente en `borradores/lotes_gemini/` (lotes de hasta 20 artículos) para pasar por el flujo de redacción periodística asistida antes de publicarse.

## Estándar de redacción periodística y control de estilo (Etapa 9)

Toda ficha publicada que pase por el flujo editorial sigue un estándar periodístico sobrio, verificable y libre de texto de plantilla:

1. **Estructura de tres párrafos:**
   - **Párrafo 1 (lead factual):** qué ocurrió, cuándo, dónde y quién actúa, con atribución explícita a los medios o documentos enlazados.
   - **Párrafo 2 (contraste de fuentes y encuadres):** comparación natural de lo que aporta cada cabecera o país; si comparten país o agencia, se indica con naturalidad periodística y sin jerga de sistema.
   - **Párrafo 3 (implicación geopolítica sobria):** impacto estratégico, diplomático, económico o institucional y variables abiertas, sin lenguaje predictivo determinista.
2. **Prohibiciones de publicación (validadas automáticamente en Etapa 9):**
   - Cero plantillas robóticas RSS ni fugas internas (*"Los titulares RSS enlazados..."*, *"Esta ficha no reproduce sus descripciones RSS..."*, *"La persona editora debe..."*, *"monitoreo diario automatizado"*).
   - Cero clichés robóticos de LLM (lista negra en `eje_global/ai/validator_stage9.py` y `prompts/transformacion_periodistica_v1.md`).
   - Cero predicciones deterministas (*"ocurrirá con certeza"*, *"es seguro que"*), cero recortes truncados (`...`) y cero fugas de chips de adjuntos (`lote_XX.json`).
3. **Idioma y enrutamiento:** el titular, el resumen (`informative_summary` / `resumen_neutral`) y el cuerpo se redactan en **español claro**, conservando `original_language`, `original_headline` y `route_to_global` para que los artículos de origen no hispanohablante sigan enrutándose exclusivamente a **Agenda global**.

## Análisis y neutralidad

Separar lo que informa una fuente de la interpretación editorial. Aplicar las lentes realista (intereses, capacidades, seguridad y poder) y liberal (instituciones, normas, cooperación e interdependencia) o las cuatro escuelas teóricas solo cuando haya evidencia pertinente. Si no la hay, decirlo expresamente; no crear una falsa equivalencia.

## Flujo diario y revisión humana (modo Gemini sin API · $0)

`scripts/update_news.py` recopila candidatos de los **93 feeds RSS en 15 idiomas**, sincroniza `archive/events/` y `data/articles.json`, y crea un informe de revisión en `borradores/`. Las notas en castellano se enrutan a su región correspondiente y portada; las notas en otros idiomas se enrutan exclusivamente a **Agenda global** como contraste documental.

A continuación, el workflow `.github/workflows/daily-geopolitics.yml` ejecuta dos controles permanentes:
1. **`scripts/validate_editorial.py --check-links`:** valida metadatos, enlaces y audita la prosa periodística (Etapa 9), emitiendo **advertencias visibles en el PR** (sin bloquear la fusión) si quedan borradores RSS sin redactar o alertas de estilo.
2. **`scripts/export_pending_editorial_batches.py --batch-size 20 --clean`:** agrupa automáticamente los borradores RSS pendientes en lotes JSON de hasta **20 artículos** dentro de `borradores/lotes_gemini/` (`lote_01.json`, … + `INDICE.md`) listos para procesarse con tu suscripción de Gemini (sin API Key, costo $0) usando el prompt canónico [`prompts/transformacion_periodistica_v1.md`](./prompts/transformacion_periodistica_v1.md).

La respuesta en Markdown de Gemini se aplica de forma determinista y auditada mediante `scripts/apply_gemini_markdown.py` (con filtro de chips de adjunto, validación de Etapa 9 y registro inmutable en `correction_log`). El workflow abre o actualiza el PR `borrador-diario`; no debe fusionarlo ni publicar por sí mismo. La persona editora comprueba relevancia, región, fuentes, duplicados, prosa periodística y correcciones antes de fusionar. GitHub Pages compila `dist/` desde `archive/` y publica los cambios tras la fusión en `main`.

El límite de **45 noticias por ciclo diario** (ampliable técnicamente hasta **100** en recuperación tras varios días sin fusión, con una ventana RSS de 3 a 14 días) es un máximo técnico, no una cuota diaria ni una promesa de cantidad. El volumen final depende de feeds disponibles, relevancia, fuentes y revisión.

Las retiradas editoriales posteriores a la publicación siguen el principio de **archivo inmutable**: no se borra el registro JSON de `archive/events/`, sino que se marca `editorial_status: "archived"` con su entrada `CorrectionLog`, y se retira de `data/articles.json`, `articulos/` y `sitemap.xml`. Los informes en `borradores/` se conservan para auditoría reciente y pueden depurarse periódicamente una vez cerrados los ciclos anteriores.

## Correcciones y controles de acceso

Las correcciones factuales se tramitan mediante el canal indicado en la [guía editorial](./guia-editorial.html#correcciones), se documenta el cambio y se conserva la fecha. La guía publica objetivos de respuesta, no una garantía de resolución si se necesita investigación adicional.

`.github/CODEOWNERS` identifica a `@Foliria` como responsable de revisión. Para hacer obligatoria la aprobación antes de fusionar, una persona con permisos de administración debe activar en GitHub la protección de `main`, exigir Pull Requests y una aprobación, y marcar **Require review from Code Owners**. El repositorio no puede imponer esas opciones solo mediante archivos del sitio; no se han cambiado ajustes remotos.
