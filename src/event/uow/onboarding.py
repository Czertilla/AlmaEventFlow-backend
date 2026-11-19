from core.uow.sqlalchemy import UnitOfWork
from event.repository.onboarding import DirectoryRepo, OnboardingRepo
from event.uow.view import ViewUOW


class OnboardingMixin:
    onboardings: OnboardingRepo


class DirectoryMixin:
    directory: DirectoryRepo


class OnboardingUOW(UnitOfWork, OnboardingMixin, DirectoryMixin): ...


class TodoUOW(ViewUOW, OnboardingUOW): ...
