from profile.repository.organization import OrganizationRepo
from profile.uow.consent import ConsentMixin
from profile.uow.outbox import OutboxMixin

from core.uow.event.organization import OrganizationAUOW
from core.uow.sqlalchemy import UnitOfWork


class OrganizationMixin:
    organizations: OrganizationRepo


class OrganizationUOW(  # pyright: ignore[reportIncompatibleVariableOverride]
    UnitOfWork, OrganizationMixin, OrganizationAUOW, ConsentMixin, OutboxMixin
): ...
