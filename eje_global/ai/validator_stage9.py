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


def _norm_basic(text: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii").lower()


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

    status = "flagged_human_review" if (blocking_issues or warnings) else "ready_for_review"
    return ValidationReport(
        status=status,
        checks_passed=checks_passed,
        warnings=warnings,
        blocking_issues=blocking_issues,
        requires_human_review=True,
    )
