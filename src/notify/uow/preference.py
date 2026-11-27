from core.uow.sqlalchemy import UnitOfWork
from notify.repository.preference import (
    NotificationSettingsRepo,
    NotificationTypeRepo,
    PreferenceRepo,
)
from notify.uow.account import AccountMixin
from notify.uow.client import ClientMixin


class PreferenceMixin:
    preferences: PreferenceRepo
    notification_types: NotificationTypeRepo
    notification_settings: NotificationSettingsRepo


class PreferenceUOW(UnitOfWork, PreferenceMixin, AccountMixin, ClientMixin): ...
