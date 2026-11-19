from profile.api.v3.schema.person import VisibleContactRead
from profile.dependency.access import PolicyDep
from profile.dependency.contact import ContactUOWDep
from profile.enum.contact import ContactType
from profile.service.contact import ContactService
from uuid import UUID

from fastapi import APIRouter

from core.schema.error import auth_responses

router = APIRouter(prefix="/persons", tags=["person"])


@router.get("/{person_id}/contacts", responses={**auth_responses()})
async def get_visible_contacts(
    person_id: UUID, policy: PolicyDep, uow: ContactUOWDep
) -> list[VisibleContactRead]:
    """The contacts of the person the caller may see: their own, everything for a
    superuser, else the kinds whose audience the owner opened to the caller. A
    hidden kind and a missing one look the same."""
    kinds = [
        kind.value
        for kind in ContactType
        if (await policy.can_view(person_id, f"contact.{kind.value}")).allow
    ]
    return [
        VisibleContactRead.from_dto(contact)
        for contact in await ContactService(uow).of_kinds(person_id, kinds)
    ]
