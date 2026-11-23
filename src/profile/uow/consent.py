from profile.repository.consent import CollectivePolicyRepo, PolicyConsentRepo
from profile.uow.absence import AbsenceMixin
from profile.uow.account import AccountMixin
from profile.uow.person_key import PersonalDataUOW


class ConsentMixin:
    policies: CollectivePolicyRepo
    consents: PolicyConsentRepo


class ConsentUOW(PersonalDataUOW, ConsentMixin, AccountMixin, AbsenceMixin): ...
