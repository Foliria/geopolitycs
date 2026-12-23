"""Modelos Pydantic v2 para el modelo de datos acumulativo de EJE GLOBAL (Documento D)."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, model_validator

RegionKey = Literal[
    "norteamerica",
    "indo-pacifico",
    "europa-eurasia",
    "america-latina",
    "oriente-medio",
    "africa",
    "global",
]

EditorialStatus = Literal[
    "draft_auto",
    "flagged_human_review",
    "published",
    "archived",
    "legacy_limited",
]

RelevanceLevel = Literal[
    "1_alta",
    "2_media",
    "3_contextual",
    "4_sin_relevancia",
]

CorroborationLevel = Literal[
    "alta_independiente",
    "media_mismo_pais",
    "independencia_no_verificada",
    "fuente_unica",
    "mismo_origen_agencia",
    "limitada_legado",
]

SourceTier = Literal[
    "primaria_oficial",
    "primaria_documento",
    "secundaria_medio",
    "agencia_cable",
    "analisis_think_tank",
    "otro",
]

ClaimStatus = Literal[
    "hecho_corroborado",
    "no_corroborado",
    "fuente_unica",
    "en_disputa",
]

TheoreticalSchool = Literal[
    "realismo_politico",
    "economia_politica_internacional",
    "constructivismo",
    "teoria_critica",
]

ScenarioType = Literal[
    "continuidad",
    "escalada",
    "desescalada",
    "transformacion_estructural",
]

ActorType = Literal[
    "estado",
    "organizacion_internacional",
    "empresa",
    "institucion_financiera",
    "organizacion_social",
    "actor_no_estatal",
]

RelationType = Literal[
    "cooperacion",
    "competencia",
    "dependencia",
    "alianza",
    "conflicto",
    "intercambio_comercial",
    "influencia",
]

InfrastructureCategory = Literal[
    "estrecho_maritimo",
    "canal",
    "region_polar",
    "cables_submarinos",
    "corredor_energetico",
    "ruta_comercial",
    "infraestructura_digital",
]


class SourceDocument(BaseModel):
    source_id: str = Field(min_length=3)
    url: str = ""
    publisher_id: str = ""
    publisher_name: str
    author: str | None = None
    source_country: str | None = None
    source_region: str | None = None
    language: str = "es"
    source_tier: SourceTier = "secundaria_medio"
    legacy_tipo: str | None = None
    shared_agency: str = ""
    origin_key: str = ""
    original_title: str = ""
    original_rss_excerpt: str = ""
    published_at: str | None = None
    captured_at: str | None = None
    http_status: int | None = None
    last_checked_at: str | None = None
    content_fingerprint: str | None = None
    independent: bool = False
    independence_verified: bool = False


class EventSource(BaseModel):
    source_id: str
    role: Literal["corroboracion", "origen_compartido", "contradiccion", "fuente_primaria", "referencia"] = "referencia"
    independent_verified_by_human: bool = False
    corroboration_notes: str = ""


class Claim(BaseModel):
    claim_id: str
    text: str = Field(min_length=5)
    epistemic_status: ClaimStatus
    supporting_source_ids: list[str] = Field(default_factory=list)
    contradicting_source_ids: list[str] = Field(default_factory=list)
    attribution: str = ""

    @model_validator(mode="after")
    def validate_corroborated_has_sources(self) -> "Claim":
        if self.epistemic_status == "hecho_corroborado" and not self.supporting_source_ids:
            raise ValueError("Un hecho_corroborado debe referenciar al menos un supporting_source_id.")
        return self


class HistoricalMilestone(BaseModel):
    date: str
    milestone: str
    source_ref: str | None = None


class HistoricalContext(BaseModel):
    antecedentes: list[str] = Field(default_factory=list)
    cronologia: list[HistoricalMilestone] = Field(default_factory=list)
    conflictos_previos: list[str] = Field(default_factory=list)
    acuerdos_existentes: list[str] = Field(default_factory=list)
    relaciones_institucionales: list[str] = Field(default_factory=list)
    recursos_infraestructuras: list[str] = Field(default_factory=list)


class StrategicInterest(BaseModel):
    actor_id: str
    actor_name: str
    interes: str
    evidencia_claim_ids: list[str] = Field(default_factory=list)


class TheoreticalEvidenceRef(BaseModel):
    claim_id: str
    resumen: str


class TheoreticalPerspective(BaseModel):
    escuela: TheoreticalSchool
    autores_referencia: list[str] = Field(default_factory=list)
    evidencia_suficiente: bool = True
    conceptos_utilizados: list[str] = Field(default_factory=list)
    pregunta_analitica: str = ""
    evidencia_disponible: list[TheoreticalEvidenceRef] = Field(default_factory=list)
    interpretacion: str = ""
    limitaciones: str = ""
    explicaciones_alternativas: str = ""

    @model_validator(mode="after")
    def enforce_non_decorative_rigor(self) -> "TheoreticalPerspective":
        if self.evidencia_suficiente:
            missing = []
            if not self.conceptos_utilizados:
                missing.append("conceptos_utilizados")
            if not self.pregunta_analitica.strip():
                missing.append("pregunta_analitica")
            if not self.evidencia_disponible:
                missing.append("evidencia_disponible")
            if not self.interpretacion.strip():
                missing.append("interpretacion")
            if not self.limitaciones.strip():
                missing.append("limitaciones")
            if not self.explicaciones_alternativas.strip():
                missing.append("explicaciones_alternativas")
            if missing:
                raise ValueError(
                    f"La perspectiva {self.escuela} con evidencia_suficiente=True "
                    f"requiere completar: {', '.join(missing)}."
                )
        return self


class ProspectiveScenario(BaseModel):
    tipo: ScenarioType
    titulo: str = ""
    supuestos: list[str] = Field(default_factory=list)
    variables: list[str] = Field(default_factory=list)
    indicadores_observables: list[str] = Field(default_factory=list)
    posibles_consecuencias: list[str] = Field(default_factory=list)
    incertidumbres: list[str] = Field(default_factory=list)


class ConfidenceAndLimits(BaseModel):
    nivel_confianza: Literal["alto", "medio", "bajo"] = "bajo"
    vacios_informacion: list[str] = Field(default_factory=list)
    riesgos_sesgo: list[str] = Field(default_factory=list)
    nota_metodologica: str = ""


class ValidationReport(BaseModel):
    status: Literal["ready_for_review", "flagged_human_review", "legacy_unvalidated"] = "flagged_human_review"
    checks_passed: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    blocking_issues: list[str] = Field(default_factory=list)
    requires_human_review: bool = True


class AnalysisVersion(BaseModel):
    analysis_version_id: str
    version_number: int = Field(ge=1)
    created_at: str
    created_by: str = "pipeline"
    supersedes_version_id: str | None = None
    historical_context: HistoricalContext = Field(default_factory=HistoricalContext)
    strategic_interests: list[StrategicInterest] = Field(default_factory=list)
    theoretical_perspectives: dict[TheoreticalSchool, TheoreticalPerspective] = Field(default_factory=dict)
    prospective_scenarios: list[ProspectiveScenario] = Field(default_factory=list)
    confidence_and_limits: ConfidenceAndLimits = Field(default_factory=ConfidenceAndLimits)
    validation_report: ValidationReport = Field(default_factory=ValidationReport)


class StrategicGeography(BaseModel):
    ubicaciones: list[str] = Field(default_factory=list)
    coordenadas_geojson: dict[str, Any] | None = None
    rutas_o_recursos: list[str] = Field(default_factory=list)
    descripcion: str = ""


class RelatedEventLink(BaseModel):
    target_event_id: str
    relation_type: Literal["antecedente", "escalada", "respuesta", "continuacion", "relacionado"] = "relacionado"
    rationale: str = ""


class CorrectionLog(BaseModel):
    correction_id: str
    event_id: str
    date_utc: str
    correction_type: Literal["factual", "fuente", "clasificacion", "editorial"]
    field_changed: str
    before_summary: str
    after_summary: str
    reason: str
    issue_url: str | None = None
    author: str = "@Foliria"


class Actor(BaseModel):
    actor_id: str
    canonical_name: str
    actor_type: ActorType
    aliases: list[str] = Field(default_factory=list)
    iso_code: str | None = None
    region: RegionKey | None = None
    description: str = ""


class ActorRelation(BaseModel):
    relation_id: str
    source_actor_id: str
    target_actor_id: str
    relation_type: RelationType
    directed: bool = True
    epistemic_status: Literal["documentada", "hipotesis_analitica"]
    event_id: str | None = None
    evidence_source_ids: list[str] = Field(default_factory=list)
    rationale: str = ""
    valid_from: str | None = None
    valid_to: str | None = None

    @model_validator(mode="after")
    def enforce_documented_evidence(self) -> "ActorRelation":
        if self.epistemic_status == "documentada" and not self.evidence_source_ids:
            raise ValueError("Una relación documentada debe incluir evidence_source_ids verificables.")
        return self


class StrategicInfrastructure(BaseModel):
    infrastructure_id: str
    slug: str
    name: str
    code: str = ""
    category: InfrastructureCategory
    region: RegionKey = "global"
    summary: str
    strategic_importance: str = ""
    flows_and_resources: str = ""
    risks_and_uncertainties: str = ""
    key_actors: list[str] = Field(default_factory=list)
    geojson: dict[str, Any] | None = None
    baseline_timeline: list[HistoricalMilestone] = Field(default_factory=list)


class Dossier(BaseModel):
    dossier_id: str
    slug: str
    title: str
    subtitle: str = ""
    region: RegionKey = "global"
    research_questions: list[str] = Field(default_factory=list)
    framework_summary: str = ""
    status: Literal["activo", "en_seguimiento", "cerrado"] = "activo"
    event_ids: list[str] = Field(default_factory=list)
    actor_ids: list[str] = Field(default_factory=list)
    infrastructure_ids: list[str] = Field(default_factory=list)
    primary_documents: list[dict[str, str]] = Field(default_factory=list)
    updated_at: str


class AITrace(BaseModel):
    trace_id: str
    run_id: str
    event_id: str | None = None
    stage: str
    model_provider: str = "deepseek"
    model_id: str = "deepseek-chat"
    prompt_name: str
    prompt_version: str
    prompt_sha256: str
    input_source_ids: list[str] = Field(default_factory=list)
    executed_at: str
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    validation_outcome: str = "ok"
    human_edited: bool = False
    human_edit_notes: str = ""


class EventImage(BaseModel):
    """Metadatos opcionales de imagen local WebP con licencia CC0 / Dominio Público."""

    path: str
    alt: str = ""
    source: str = ""
    license: str = ""
    origin_url: str = ""
    width: int | None = None
    height: int | None = None


class EventRecord(BaseModel):
    """Registro canónico acumulativo de un acontecimiento geopolítico (v0/v1/v2 legado y v3 completo)."""

    event_id: str
    slug: str
    schema_version: Literal[0, 1, 2, 3] = 3
    editorial_status: EditorialStatus = "draft_auto"

    # Núcleo periodístico (Secciones 1-6 de la ficha v3)
    headline: str
    event_summary: str = ""
    informative_summary: str = ""
    original_language: str = "es"
    route_to_global: bool = False
    original_headline: str | None = None
    original_summary: str | None = None
    event_date: str  # YYYY-MM-DD
    captured_at: str | None = None
    published_at: str | None = None
    updated_at: str
    read_time: str = "4 min"
    image: EventImage | None = None

    # Clasificación temática y geográfica (Etapas 2 y 3)
    primary_region: RegionKey
    region_label: str
    regions: list[RegionKey] = Field(default_factory=list)
    countries: list[str] = Field(default_factory=list)
    strategic_sectors: list[str] = Field(default_factory=list)
    event_type: str = ""
    tags: list[str] = Field(default_factory=list)
    relevance_level: RelevanceLevel | None = None
    relevance_justification: str = ""

    # Fuentes y corroboración (Etapa 4)
    source_name: str = "EJE GLOBAL"
    corroboration_level: CorroborationLevel = "limitada_legado"
    triangulation_level: Literal["Alto", "Medio", "Bajo"] | None = None
    sources: list[SourceDocument] = Field(default_factory=list)
    event_sources: list[EventSource] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)

    # Relaciones transversales (Etapas 5, 7, 11)
    actor_names: list[str] = Field(default_factory=list)
    actor_ids: list[str] = Field(default_factory=list)
    actor_relations: list[ActorRelation] = Field(default_factory=list)
    strategic_geography: StrategicGeography = Field(default_factory=StrategicGeography)
    infrastructure_ids: list[str] = Field(default_factory=list)
    dossier_ids: list[str] = Field(default_factory=list)
    related_events: list[RelatedEventLink] = Field(default_factory=list)

    # Versionado inmutable de análisis y correcciones (Etapa 11)
    current_analysis_version: int = 0
    analysis_versions: list[AnalysisVersion] = Field(default_factory=list)
    corrections: list[CorrectionLog] = Field(default_factory=list)

    # Campos preservados de compatibilidad con fichas legadas (v0/v1/v2)
    is_dossier: bool = False
    body: list[str] = Field(default_factory=list)
    selection_reason: str = ""
    coverage_reports: list[dict[str, str]] = Field(default_factory=list)
    perspectives: list[dict[str, str]] = Field(default_factory=list)
    legacy_analysis_lenses: dict[str, str] | None = None
    editorial_review_required: bool = True

    @model_validator(mode="after")
    def validate_versions_and_v3(self) -> "EventRecord":
        if self.analysis_versions:
            nums = [v.version_number for v in self.analysis_versions]
            if len(nums) != len(set(nums)):
                raise ValueError("analysis_versions contiene version_number duplicados.")
            if nums != sorted(nums):
                raise ValueError("analysis_versions debe estar ordenado crecientemente por version_number.")
            if self.current_analysis_version not in nums:
                raise ValueError("current_analysis_version debe corresponder a una versión existente.")
        if self.schema_version == 3:
            if self.relevance_level is None or not self.relevance_justification.strip():
                raise ValueError("Una ficha v3 requiere relevance_level y relevance_justification.")
            if not self.analysis_versions:
                raise ValueError("Una ficha v3 requiere al menos una versión en analysis_versions.")
        return self

    def current_analysis(self) -> AnalysisVersion | None:
        for version in self.analysis_versions:
            if version.version_number == self.current_analysis_version:
                return version
        return self.analysis_versions[-1] if self.analysis_versions else None

    def is_routed_to_global(self) -> bool:
        lang = (self.original_language or "es").strip().lower().split("-")[0]
        return self.route_to_global or (lang != "es")
