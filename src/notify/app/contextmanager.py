from logging import getLogger

from fastapi import FastAPI
from faststream import FastStream

from core.app.contextmanager import AppContextManager
from core.broker.kafka import broker
from notify.dependency._uow import notify_sessionmaker
from notify.service.preference import PreferenceService
from notify.uow.outbox import OutboxUOW, RetryUOW
from notify.uow.preference import PreferenceUOW
from notify.worker.outbox import OutboxPublisher
from notify.worker.retry import RetryWorker

logger = getLogger()


class NotifyContextManager(AppContextManager):
    def __init__(self) -> None:
        super().__init__()
        self.outbox_publisher = OutboxPublisher(
            OutboxUOW(notify_sessionmaker()), broker
        )
        self.retry_worker = RetryWorker(RetryUOW(notify_sessionmaker()))

    async def startup(self, app: FastAPI | FastStream) -> None:
        """Start notify background workers (outbox publisher, retry worker)."""
        await super().startup(app)
        try:
            await PreferenceService(PreferenceUOW(notify_sessionmaker())).sync_types()
        except Exception:
            logger.exception("Notification types were not synced")
        self.outbox_publisher.start()
        self.retry_worker.start()

    async def shutdown(self, app: FastAPI | FastStream) -> None:
        """Stop notify background workers."""
        await self.retry_worker.stop()
        await self.outbox_publisher.stop()
        await super().shutdown(app)
