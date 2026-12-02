from core.uow.sqlalchemy import UnitOfWork
from event.repository.roster import RosterRepo
from event.repository.settings import (
    AutomationRepo,
    CollectiveSettingsRepo,
    ReminderLogRepo,
    SettingsChangeLogRepo,
    SettingsPresetRepo,
    StatusTransitionLogRepo,
)
from event.uow.collective import CollectiveMixin
from event.uow.me import EventComposeUOW
from event.uow.member import MemberMixin
from event.uow.view import ViewMixin, ViewUOW


class SettingsMixin:
    collective_settings: CollectiveSettingsRepo
    presets: SettingsPresetRepo
    settings_changes: SettingsChangeLogRepo


class AutomationMixin:
    automation: AutomationRepo
    reminder_log: ReminderLogRepo
    transitions: StatusTransitionLogRepo


class CollectiveSettingsUOW(
    UnitOfWork, SettingsMixin, CollectiveMixin, MemberMixin, ViewMixin
):
    roster: RosterRepo


class AutomationUOW(
    ViewUOW, SettingsMixin, AutomationMixin, CollectiveMixin, MemberMixin
): ...


class AutoStatusUOW(EventComposeUOW, ViewMixin, SettingsMixin, AutomationMixin): ...
