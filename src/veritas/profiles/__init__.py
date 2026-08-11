"""Domain profiles. ARCHITECTURE §9, §16.1.

The core is domain-neutral. Profiles are policy, are arguable, and are the unit of
dispute. `space` is the beachhead profile; `tender` applies the identical machinery
to procurement documents, where the same defect — an obligation nobody noticed was
never discharged — is measured in lost bids rather than lost spacecraft.
"""
from .space import PROFILE_HONESTY as SPACE_HONESTY
from .space import SPACE_SCHEMAS
from .tender import PROFILE_HONESTY as TENDER_HONESTY
from .tender import TENDER_SCHEMAS

#: Back-compatible alias: `PROFILE_HONESTY` meant the space profile before the
#: registry existed, and the space beachhead still owns the unqualified name.
PROFILE_HONESTY = SPACE_HONESTY

PROFILES = {
    "space": (SPACE_SCHEMAS, SPACE_HONESTY),
    "tender": (TENDER_SCHEMAS, TENDER_HONESTY),
}

__all__ = [
    "PROFILES",
    "PROFILE_HONESTY",
    "SPACE_HONESTY",
    "SPACE_SCHEMAS",
    "TENDER_HONESTY",
    "TENDER_SCHEMAS",
]
