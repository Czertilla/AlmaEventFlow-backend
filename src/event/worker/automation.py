from datetime import UTC, datetime

from core.config.settings import settings
from core.worker.polling import PollingWorker
from event.service.automation import ReminderService, StatusAutomationService
from event.uow.settings import AutomationUOW, AutoStatusUOW


class CollectiveAutomationWorker(PollingWorker):
    """Sends the scheduled reminders and applies the status rules of collectives."""

    def __init__(self, reminders: AutomationUOW, statuses: AutoStatusUOW) -> None:
        super().__init__("event-automation", settings.AUTOMATION_POLL_SECONDS)
        self._reminders = reminders
        self._statuses = statuses

    async def work(self) -> int:
        now = datetime.now(UTC)
        sent = await ReminderService(self._reminders).run_due(now)
        moved = await StatusAutomationService(self._statuses).run_due(now)
        return sent + moved
