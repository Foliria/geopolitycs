# Línea Editorial y Protocolo de Publicación — EJE GLOBAL

## 1. Principio de Neutralidad y Rigor Analítico
**EJE GLOBAL** es un medio de análisis geopolítico independiente con enfoque **estrictamente neutral, sobrio y analítico**, inspirado en el estándar de publicaciones estratégicas de referencia internacional como *Foreign Affairs*, *The Economist*, *Financial Times* y *Chatham House*.

### Criterios de redacción
- **Cobertura diaria objetivo:** **30 noticias y análisis** distribuidos equilibradamente entre las regiones del portal (*Norteamérica, Indo-Pacífico, Europa y Eurasia, América Latina y Oriente Medio*).
- **Ejes temáticos obligatorios de la geopolítica contemporánea:**
  - Guerras, conflictos interestatales y guerras civiles.
  - Cumbres internacionales, tratados y cooperación multilateral.
  - Crisis diplomáticas y litigios territoriales o marítimos.
  - Mercados globales, energía, cadenas de suministro y sanciones.
  - Piratería y seguridad de rutas marítimas.
  - Crisis humanitarias, hambrunas y epidemias / bioseguridad.
  - Inteligencia artificial, semiconductores y soberanía tecnológica.
  - Hallazgos científicos relevantes para la humanidad con impacto estratégico.
- **Fuentes de referencia:** Priorizar información contrastada de agencias noticiosas y medios occidentales e internacionales de primer nivel (*EFE, Reuters, Associated Press (AP), AFP, Financial Times, Foreign Affairs, The Economist, BBC, DW, France 24*, informes de organismos multilaterales como ONU/OMS/IEA y think tanks reconocidos).
- **Atribución obligatoria en cada afirmación:** Por principio de neutralidad periodística, **toda afirmación factual, cifra o dato estratégico debe señalar explícitamente su fuente en el cuerpo del texto** (ej. *"según despachos de Reuters"*, *"de acuerdo con la agencia EFE"*, *"conforme a reportes de Financial Times / BBC / ONU"*). Nunca presentar información sin atribuir su origen, y listar siempre las agencias o medios consultados al final de cada artículo en el bloque de fuentes.
- **Tono neutral y equilibrado:** Evitar adjetivos sensacionalistas, lenguaje partidista o juicios morales. Presentar los intereses estratégicos, restricciones económicas y cálculos de seguridad de todos los actores involucrados.
- **Profundidad y retención de lectura:** Cada artículo debe tener entre **6 y 8 párrafos sustanciales** (~700–1,000 palabras) estructurados con:
  1. **Hecho central y contexto inmediato.**
  2. **Antecedentes históricos o estructurales.**
  3. **Posición e intereses de los actores principales** (sin sesgo).
  4. **Implicaciones económicas, energéticas o tecnológicas.**
  5. **Escenarios y perspectivas a mediano plazo.**
- **Transparencia:** Distinguir siempre entre hechos verificados, declaraciones oficiales y proyecciones analíticas.

## 2. Filtro de Revisión Humana (Pre-Publicación)
**Ninguna noticia generada por la automatización diaria debe publicarse en línea sin aprobación previa del editor.**

1. La automatización guarda primero los borradores del día en `borradores/YYYY-MM-DD-borrador.json` y un resumen legible en `borradores/YYYY-MM-DD-revision.md`.
2. El editor revisa los titulares, fuentes, neutralidad del enfoque y extensión de los textos.
3. Solo tras el visto bueno explícito del editor se incorporan a `data/articles.json`, se regeneran las páginas HTML con `scripts/build_pages.ps1` y se suben a GitHub Pages.
