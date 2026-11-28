from fastapi import FastAPI
from faststream import FastStream

from core.app.contextmanager import AppContextManager
from event.dependency._uow import event_sessionmaker
from event.uow.settings import AutomationUOW, AutoStatusUOW
from event.worker.automation import CollectiveAutomationWorker


class EventContextManager(AppContextManager):
    def __init__(self) -> None:
        super().__init__()
        maker = event_sessionmaker()
        self.automation = CollectiveAutomationWorker(
            AutomationUOW(maker), AutoStatusUOW(maker)
        )

    async def startup(self, app: FastAPI | FastStream) -> None:
        await super().startup(app)
        self.automation.start()

    async def shutdown(self, app: FastAPI | FastStream) -> None:
        await self.automation.stop()
        await super().shutdown(app)
