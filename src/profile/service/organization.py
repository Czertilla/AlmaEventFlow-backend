from datetime import UTC, datetime
from logging import getLogger
from profile.uow.organization import OrganizationUOW

from core.enum.notify import NotificationCategory
from core.schema.message.org import OrganizationData
from core.service.base import required_transaction
from core.service.event.organization import (
    OrganizationEventService as BaseService,
)

logger = getLogger(__name__)

COLLECTIVE = "collective"


class OrganizationService(BaseService[OrganizationUOW]):
    @staticmethod
    def _validate_data(organization: OrganizationData):
        return {
            "id": organization.id,
            "type": organization.type,
            "principal_id": organization.principal_id,
        }

    @required_transaction
    async def _create(self, organization: OrganizationData):
        await self.uow.organizations.add_n_return(
            data=self._validate_data(organization)
        )

    @required_transaction
    async def _upsert(self, organization: OrganizationData):
        before = await self.uow.organizations.get(organization.id)
        previous = before.principal_id if before is not None else None
        await self.uow.organizations.upsert(data=self._validate_data(organization))
        if (
            organization.type == COLLECTIVE
            and previous is not None
            and previous != organization.principal_id
        ):
            await self._tell_new_leader(organization)

    @required_transaction
    async def _tell_new_leader(self, organization: OrganizationData) -> None:
        """The members who agreed to the collective's policy agreed to its leader as
        a role: the consent stays, and they are told who holds the role now."""
        holders = await self.uow.consents.holders(organization.id) - {
            organization.principal_id
        }
        if not holders:
            return
        policies = await self.uow.policies.of_collective(organization.id)
        name = policies[0].collective_name if policies else organization.name
        await self.uow.notification_outbox.enqueue_to_persons(
            [
                (
                    person_id,
                    "Новый руководитель коллектива",
                    f"Сменился руководитель коллектива «{name}». Ваше согласие на "
                    "политику доступа к данным дано руководителю как роли и "
                    "продолжает действовать для нового руководителя. Отозвать его "
                    "можно в любой момент в разделе «Доступ к данным».",
                    {
                        "kind": "collective_leader_changed",
                        "collective_id": str(organization.id),
                    },
                )
                for person_id in sorted(holders)
            ],
            NotificationCategory.system.value,
            datetime.now(UTC),
        )
