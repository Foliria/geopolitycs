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
- No se genera un resumen neutral del texto completo cuando el pipeline solo dispone de metadatos RSS; ese campo queda pendiente de la consulta y revisión humana.

## Análisis y neutralidad

Separar lo que informa una fuente de la interpretación editorial. Aplicar las lentes realista (intereses, capacidades, seguridad y poder) y liberal (instituciones, normas, cooperación e interdependencia) solo cuando haya evidencia pertinente. Si no la hay, decirlo expresamente; no crear una falsa equivalencia.

## Flujo y revisión humana

`scripts/update_news.py` recopila candidatos de los **93 feeds RSS en 15 idiomas**, sincroniza `archive/events/` y `data/articles.json`, y crea un informe de revisión en `borradores/`. Las notas en castellano se enrutan a su región correspondiente y portada; las notas en otros idiomas se enrutan exclusivamente a **Agenda global** como contraste documental. El workflow abre o actualiza el PR `borrador-diario`; no debe fusionarlo ni publicar por sí mismo. La persona editora comprueba relevancia, región, fuentes, duplicados, límites de evidencia y correcciones antes de fusionar. GitHub Pages compila `dist/` desde `archive/` y publica los cambios tras la fusión en `main`.

El límite de **45 noticias por ciclo diario** (ampliable técnicamente hasta **100** en recuperación tras varios días sin fusión, con una ventana RSS de 3 a 14 días) es un máximo técnico, no una cuota diaria ni una promesa de cantidad. El volumen final depende de feeds disponibles, relevancia, fuentes y revisión.

Las retiradas editoriales posteriores a la publicación siguen el principio de **archivo inmutable**: no se borra el registro JSON de `archive/events/`, sino que se marca `editorial_status: "archived"` con su entrada `CorrectionLog`, y se retira de `data/articles.json`, `articulos/` y `sitemap.xml`. Los informes en `borradores/` se conservan para auditoría reciente y pueden depurarse periódicamente una vez cerrados los ciclos anteriores.

## Correcciones y controles de acceso

Las correcciones factuales se tramitan mediante el canal indicado en la [guía editorial](./guia-editorial.html#correcciones), se documenta el cambio y se conserva la fecha. La guía publica objetivos de respuesta, no una garantía de resolución si se necesita investigación adicional.

`.github/CODEOWNERS` identifica a `@Foliria` como responsable de revisión. Para hacer obligatoria la aprobación antes de fusionar, una persona con permisos de administración debe activar en GitHub la protección de `main`, exigir Pull Requests y una aprobación, y marcar **Require review from Code Owners**. El repositorio no puede imponer esas opciones solo mediante archivos del sitio; no se han cambiado ajustes remotos.
