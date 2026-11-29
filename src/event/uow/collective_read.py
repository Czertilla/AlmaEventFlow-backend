from event.repository.roster import RosterRepo
from event.uow.collective_profile import CollectiveProfileUOW
from event.uow.settings import SettingsMixin
from event.uow.view import ViewUOW


class CollectiveReadUOW(ViewUOW, CollectiveProfileUOW, SettingsMixin):
    roster: RosterRepo
