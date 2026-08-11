"""The compilation plane — untrusted, measured, fault-contained. ARCHITECTURE §8."""
from .corpus import Corpus, DEFAULT_CORPUS, Pattern, resolve_unit, slug
from .formalizers import (
    AnthropicFormalizer, GeminiFormalizer, OpenAIFormalizer, RelationKeywordFormalizer,
    TemplatePatternFormalizer, UnitAnchoredFormalizer, available_llm_formalizers,
    default_fleet, fleet_with_llms,
)
from .plane import (
    ATTESTATION_ROLES, Candidate, CompileResult, Formalizer, NVersionCompiler,
    VendorQuota, VendorQuotaViolation, attest, semantically_equal,
)
__all__ = [
    "ATTESTATION_ROLES",
    "DEFAULT_CORPUS",
    "AnthropicFormalizer",
    "Candidate",
    "CompileResult",
    "Corpus",
    "Formalizer",
    "GeminiFormalizer",
    "NVersionCompiler",
    "OpenAIFormalizer",
    "Pattern",
    "RelationKeywordFormalizer",
    "TemplatePatternFormalizer",
    "UnitAnchoredFormalizer",
    "VendorQuota",
    "VendorQuotaViolation",
    "attest",
    "available_llm_formalizers",
    "default_fleet",
    "fleet_with_llms",
    "resolve_unit",
    "semantically_equal",
    "slug",
]
