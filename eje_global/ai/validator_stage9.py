"""Etapa 9: Validador editorial determinista, firewall epistémico y control anti-alucinación."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from eje_global.schemas.models import EventRecord, ValidationReport

REQUIRED_SCHOOLS = (
    "realismo_politico",
    "economia_politica_internacional",
    "constructivismo",
    "teoria_critica",
)

REQUIRED_SCENARIO_TYPES = (
    "continuidad",
    "escalada",
    "desescalada",
    "transformacion_estructural",
)

DETERMINISTIC_PREDICTION_RE = re.compile(
    r"\b(?:ocurrira\s+con\s+certeza|es\s+seguro\s+que|garantizado\s+que|"
    r"prediccion\s+segura|sin\s+duda\s+ocurrira|inevitablemente\s+provocara)\b",
    re.IGNORECASE,
)

INTERNAL_LEAK_PHRASES = (
    "la persona editora debe",
    "se propone para revision",
    "esta ficha no reproduce sus descripciones rss",
    "los titulares rss enlazados",
    "es una interpretacion preliminar basada en metadatos rss",
    "resumen de la resena rss",
    "monitoreo diario automatizado",
    "puedes consultar la cobertura completa en la fuente original",
    "contraste de cobertura:",
    "la agrupacion es automatica",
    "el contenido automatizado parte de titulares y metadatos rss",
)

PIPELINE_JARGON_PHRASES = (
    "flujo informativo",
    "despacho agrupado",
    "archivo json",
    "ficha automatizada",
    "metadatos rss",
)

ROBOTIC_EXCERPT_PHRASES = (
    "lectura editorial de los reportes enlazados; separa lo que publican las fuentes",
)

ATTACHMENT_CHIP_LINE_RE = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2}-)?(?:lote|batch|articles|events|borrador)[\w.\s()-]*\.(?:json|md)$"
    r"|^[\w.-]+(?:\s*\(\d+\))?\.json$",
    re.IGNORECASE,
)

ATTACHMENT_CHIP_INLINE_RE = re.compile(
    r"(?<![\w/])(?:\d{4}-\d{2}-\d{2}-)?(?:lote|batch)_\d+[\w.-]*(?:\s*\(\d+\))?\.(?:json|md)\b",
    re.IGNORECASE,
)

CITE_MARKER_RE = re.compile(r"\[\s*cite\s*:[^\]]*\]", re.IGNORECASE)

LLM_CLICHE_PHRASES = (
    "en el complejo tablero",
    "en el tablero geopolitico",
    "en un contexto marcado por",
    "en un mundo cada vez mas",
    "es importante destacar que",
    "cabe senalar que",
    "cabe destacar que",
    "juega un papel crucial",
    "desempena un papel fundamental",
    "sin lugar a dudas",
    "en ultima instancia",
    "marca un antes y un despues",
    "un hito historico",
    "en conclusion,",
    "en resumen,",
    "en este sentido,",
)

TRUNCATED_ELLIPSIS_RE = re.compile(r"(?:\.\.\.|…)\s*$")


def _norm_basic(text: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()


def strip_gemini_artifacts(text: str) -> str:
    """Elimina marcadores [cite: ...] y chips inline tipo lote_02 (1).json sin alterar la prosa."""
    if not text:
        return ""
    cleaned = CITE_MARKER_RE.sub("", text)
    cleaned = ATTACHMENT_CHIP_INLINE_RE.sub("", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip()


def detect_internal_leaks(text: str) -> list[str]:
    """Detecta frases de control editorial interno o trazas de bot RSS que nunca deben publicarse."""
    norm = _norm_basic(text or "")
    return [phrase for phrase in INTERNAL_LEAK_PHRASES if phrase in norm]


def detect_pipeline_jargon(text: str) -> list[str]:
    """Detecta jerga interna de pipeline (flujo informativo, despacho agrupado, archivo json) en nuevos lotes."""
    norm = _norm_basic(text or "")
    return [phrase for phrase in PIPELINE_JARGON_PHRASES if phrase in norm]


def detect_llm_cliches(text: str) -> list[str]:
    """Detecta muletillas y clichés robóticos de LLM en prosa editorial."""
    norm = _norm_basic(text or "")
    return [phrase for phrase in LLM_CLICHE_PHRASES if phrase in norm]


def detect_attachment_chips(text: str) -> list[str]:
    """Detecta fugas de chips de citación de adjuntos (p. ej. lote_01 (1).json) y marcadores [cite: ...]."""
    if not text:
        return []
    found: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if ATTACHMENT_CHIP_LINE_RE.match(stripped) and stripped not in found:
            found.append(stripped)
    for match in ATTACHMENT_CHIP_INLINE_RE.findall(text):
        if match not in found:
            found.append(match)
    for match in CITE_MARKER_RE.findall(text):
        if match not in found:
            found.append(match)
    return found


def is_robotic_rss_article(
    *,
    schema_version: int | None,
    informative_summary: str | None,
    excerpt: str | None,
    body: list[str] | None,
) -> bool:
    """Determina si una ficha publicada sigue en estado borrador robótico RSS pendiente de redacción."""
    if schema_version in {1, 2} and not (informative_summary or "").strip():
        return True
    excerpt_norm = _norm_basic(excerpt or "")
    if any(phrase in excerpt_norm for phrase in ROBOTIC_EXCERPT_PHRASES):
        return True
    joined_body = "\n".join(str(p or "") for p in (body or []))
    if detect_internal_leaks(joined_body):
        return True
    return False


def validate_v3_event(
    event: EventRecord,
    *,
    allowed_source_urls: set[str] | None = None,
) -> ValidationReport:
    """Audita una ficha v3 antes de permitir su paso a borrador listo para revisión humana."""
    checks_passed: list[str] = []
    warnings: list[str] = []
    blocking_issues: list[str] = []

    if event.schema_version != 3:
        return ValidationReport(
            status="legacy_unvalidated",
            warnings=["La ficha no corresponde a schema_version=3."],
            requires_human_review=True,
        )

    # 1. Trazabilidad cerrada de URLs (bloquea URLs fabricadas)
    source_ids: set[str] = set()
    origin_keys: set[str] = set()
    shared_agencies: set[str] = set()

    if not event.sources:
        blocking_issues.append("La ficha v3 no registra ninguna fuente en sources.")
    else:
        for src in event.sources:
            source_ids.add(src.source_id)
            parsed = urlparse(src.url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                blocking_issues.append(f"URL inválida en fuente {src.source_id}: {src.url!r}")
            if allowed_source_urls is not None and src.url not in allowed_source_urls:
                blocking_issues.append(
                    f"fabricated_reference_detected: la URL {src.url!r} no pertenece al lote capturado."
                )
            if src.shared_agency:
                shared_agencies.add(src.shared_agency.lower())
                origin_keys.add(f"agency:{src.shared_agency.lower()}")
            elif src.origin_key:
                origin_keys.add(src.origin_key.lower())
            elif src.publisher_id:
                origin_keys.add(f"publisher:{src.publisher_id.lower()}")
            else:
                origin_keys.add(f"host:{(parsed.hostname or '').lower()}")

    if not any("fabricated_reference_detected" in b for b in blocking_issues):
        checks_passed.append("closed_source_allowlist_ok")

    # 2. Detección de cable compartido mal etiquetado como corroboración independiente
    if event.corroboration_level == "alta_independiente" and len(origin_keys) < 2:
        blocking_issues.append(
            "corroboration_mismatch: se declaró alta_independiente pero todas las fuentes comparten el mismo origen/agencia."
        )
    else:
        checks_passed.append("corroboration_origin_consistency_ok")

    # 3. Integridad de claims y separación de hechos corroborados vs. no corroborados
    claim_map = {c.claim_id: c for c in event.claims}
    if not event.claims:
        warnings.append("No se registraron claims desagregados en Etapa 4.")
    for claim in event.claims:
        for sid in claim.supporting_source_ids + claim.contradicting_source_ids:
            if sid not in source_ids:
                blocking_issues.append(
                    f"claim_orphan_source: claim {claim.claim_id} cita source_id inexistente {sid!r}."
                )
        if claim.epistemic_status == "hecho_corroborado":
            supporting_origins = {
                (f"agency:{s.shared_agency.lower()}" if s.shared_agency else (s.origin_key or s.publisher_id or s.url))
                for s in event.sources
                if s.source_id in claim.supporting_source_ids
            }
            has_primary = any(
                s.source_tier in {"primaria_oficial", "primaria_documento"}
                for s in event.sources
                if s.source_id in claim.supporting_source_ids
            )
            if len(supporting_origins) < 2 and not has_primary:
                blocking_issues.append(
                    f"single_origin_corroboration: claim {claim.claim_id} marcado como hecho_corroborado "
                    "solo tiene un origen informativo o cable compartido."
                )

    if not any(b.startswith(("claim_orphan_source", "single_origin_corroboration")) for b in blocking_issues):
        checks_passed.append("claims_traceability_ok")

    # 4. Firewall epistémico y 4 perspectivas teóricas (Etapa 6)
    analysis = event.current_analysis()
    if analysis is None:
        blocking_issues.append("Falta análisis vigente en analysis_versions.")
    else:
        missing_schools = [s for s in REQUIRED_SCHOOLS if s not in analysis.theoretical_perspectives]
        if missing_schools:
            blocking_issues.append(
                f"Faltan perspectivas teóricas obligatorias: {', '.join(missing_schools)}."
            )
        for school, persp in analysis.theoretical_perspectives.items():
            if not persp.evidencia_suficiente:
                continue
            for ev_ref in persp.evidencia_disponible:
                claim = claim_map.get(ev_ref.claim_id)
                if claim is None:
                    blocking_issues.append(
                        f"theory_unknown_claim: {school} referencia claim_id inexistente {ev_ref.claim_id!r}."
                    )
                elif claim.epistemic_status == "no_corroborado":
                    blocking_issues.append(
                        f"epistemic_firewall_violation: {school} utiliza el claim no corroborado "
                        f"{ev_ref.claim_id!r} como base probatoria."
                    )
            interp_len = len(persp.interpretacion.strip())
            if interp_len > 1500 and "\n" not in persp.interpretacion:
                warnings.append(
                    f"theory_wall_of_text: {school} excede 1500 caracteres sin saltos de párrafo."
                )
        if not any(
            b.startswith(("theory_unknown_claim", "epistemic_firewall_violation"))
            for b in blocking_issues
        ):
            checks_passed.append("epistemic_firewall_and_theories_ok")

        # 5. Relaciones documentadas del grafo (Etapa 7)
        for rel in event.actor_relations:
            if rel.epistemic_status == "documentada":
                unknown_refs = [sid for sid in rel.evidence_source_ids if sid not in source_ids]
                if unknown_refs:
                    blocking_issues.append(
                        f"relation_unknown_source: relación documentada {rel.relation_id} cita fuentes "
                        f"inexistentes: {', '.join(unknown_refs)}."
                    )
        checks_passed.append("actor_relations_epistemic_check_ok")

        # 6. Escenarios prospectivos (Etapa 8)
        present_scenarios = {sc.tipo for sc in analysis.prospective_scenarios}
        missing_scenarios = [s for s in REQUIRED_SCENARIO_TYPES if s not in present_scenarios]
        if missing_scenarios:
            warnings.append(
                f"Escenarios prospectivos incompletos; faltan: {', '.join(missing_scenarios)}."
            )
        for sc in analysis.prospective_scenarios:
            if not sc.incertidumbres or not sc.indicadores_observables:
                warnings.append(
                    f"El escenario {sc.tipo} debe declarar incertidumbres e indicadores observables."
                )
            sc_text = _norm_basic(" ".join([sc.titulo, *sc.supuestos, *sc.posibles_consecuencias]))
            if DETERMINISTIC_PREDICTION_RE.search(sc_text):
                blocking_issues.append(
                    f"deterministic_prediction_language: el escenario {sc.tipo} usa lenguaje de predicción segura."
                )
        if not any(b.startswith("deterministic_prediction_language") for b in blocking_issues):
            checks_passed.append("prospective_scenarios_non_predictive_ok")

    # 7. Correspondencia básica titular / fecha
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", event.event_date):
        blocking_issues.append(f"event_date inválido: {event.event_date!r} (esperado YYYY-MM-DD).")
    else:
        checks_passed.append("event_date_format_ok")

    # 8. Blindaje contra fugas de control interno, recortes RSS (...) y clichés robóticos de LLM
    public_text_blocks: list[tuple[str, str]] = [
        ("headline", event.headline),
        ("event_summary", event.event_summary),
        ("informative_summary", event.informative_summary),
    ]
    for idx, paragraph in enumerate(event.body):
        public_text_blocks.append((f"body[{idx}]", paragraph))
    for claim in event.claims:
        public_text_blocks.append((f"claim:{claim.claim_id}", claim.text))
    if analysis is not None:
        for school, persp in analysis.theoretical_perspectives.items():
            if persp.evidencia_suficiente:
                public_text_blocks.append((f"theory:{school}", persp.interpretacion))
                public_text_blocks.append((f"theory:{school}:alt", persp.explicaciones_alternativas))

    found_leaks: set[str] = set()
    found_cliches: set[str] = set()
    for field_name, block in public_text_blocks:
        if not block:
            continue
        for leak in detect_internal_leaks(block):
            found_leaks.add(f"{field_name}→'{leak}'")
        for cliche in detect_llm_cliches(block):
            found_cliches.add(cliche)
        if field_name in {"event_summary", "informative_summary"} or field_name.startswith("body["):
            if TRUNCATED_ELLIPSIS_RE.search(block.strip()):
                blocking_issues.append(
                    f"truncated_rss_excerpt_detected: {field_name} termina truncado con puntos suspensivos."
                )

    if found_leaks:
        blocking_issues.append(
            f"internal_leak_detected: se filtraron instrucciones o texto de bot en {', '.join(sorted(found_leaks))}."
        )
    else:
        checks_passed.append("no_internal_editorial_leaks_ok")

    if len(found_cliches) >= 3:
        blocking_issues.append(
            f"llm_cliche_excess: se detectaron {len(found_cliches)} clichés robóticos ({', '.join(sorted(found_cliches))})."
        )
    elif found_cliches:
        warnings.append(
            f"llm_cliche_warning: revisar estilo para retirar muletillas ({', '.join(sorted(found_cliches))})."
        )
    else:
        checks_passed.append("editorial_style_anti_cliche_ok")

    status = "flagged_human_review" if (blocking_issues or warnings) else "ready_for_review"
    return ValidationReport(
        status=status,
        checks_passed=checks_passed,
        warnings=warnings,
        blocking_issues=blocking_issues,
        requires_human_review=True,
    )
