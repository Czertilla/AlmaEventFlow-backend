from profile.dependency.access_request import limited
from profile.uow.consent import ConsentUOW
from profile.utils.rate_limit import RateLimiter
from typing import Annotated

from fastapi import Depends

from core.config.settings import settings

from ._uow import UOWDep

ConsentUOWDep = Annotated[ConsentUOW, Depends(UOWDep(ConsentUOW))]

PUBLISH_LIMIT = RateLimiter(lambda: settings.POLICY_VERSIONS_PER_HOUR)
REVEAL_LIMIT = RateLimiter(lambda: settings.CONSENT_REVEALS_PER_HOUR)
POLICY_EXPORT_LIMIT = RateLimiter(lambda: settings.ACCESS_EXPORTS_PER_HOUR)

PublishLimitDep = Annotated[None, Depends(limited(PUBLISH_LIMIT))]
RevealLimitDep = Annotated[None, Depends(limited(REVEAL_LIMIT))]
PolicyExportLimitDep = Annotated[None, Depends(limited(POLICY_EXPORT_LIMIT))]
