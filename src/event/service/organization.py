from logging import getLogger
from typing import Any

from core.schema.message.org import OrganizationData
from core.service.base import required_transaction
from core.service.event.organization import OrganizationEventService
from event.models.collective import CollectiveORM
from event.uow.organization import OrganizationUOW

logger = getLogger(__name__)


class OrganizationService(OrganizationEventService[OrganizationUOW]):
    @staticmethod
    def _data(organization: OrganizationData) -> dict[str, Any]:
        """Only a collective keeps its university here."""
        exclude = None if organization.type == "collective" else {"university_id"}
        return organization.model_dump(exclude=exclude)

    @required_transaction
    async def _create(self, organization: OrganizationData):
        data = self._data(organization)
        if organization.type == "collective":
            collective = CollectiveORM(**data)
            session = self.uow.organizations.session
            session.add(collective)
            await session.flush([collective])
        else:
            await self.uow.organizations.add_n_return(data)

    @required_transaction
    async def _upsert(self, organization: OrganizationData):
        data = self._data(organization)
        if organization.type == "collective":
            await self.uow.organizations.session.merge(CollectiveORM(**data))
        else:
            await self.uow.organizations.upsert(data=data)
