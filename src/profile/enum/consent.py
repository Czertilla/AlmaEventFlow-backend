from enum import StrEnum

from core.enum.profile import ConsentState

__all__ = ["ConsentAction", "ConsentState"]


class ConsentAction(StrEnum):
    GIVEN = "given"
    REVOKED = "revoked"
