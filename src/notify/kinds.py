from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from core.enum.notify import NotificationType, TransportTypeEnum

_email = TransportTypeEnum.email
_webpush = TransportTypeEnum.webpush
_telegram = TransportTypeEnum.telegram

SECURITY = frozenset({_email, _webpush})
QUIET = frozenset({_webpush, _telegram})


@dataclass(frozen=True, slots=True)
class TypeSpec:
    key: str
    label: str
    group: str
    defaults: frozenset[TransportTypeEnum]
    essential: bool = False


SPECS: tuple[TypeSpec, ...] = (
    TypeSpec(
        NotificationType.security_login,
        "Вход в аккаунт",
        "Безопасность",
        SECURITY,
        essential=True,
    ),
    TypeSpec(
        NotificationType.account_link,
        "Привязка профиля",
        "Безопасность",
        SECURITY,
        essential=True,
    ),
    TypeSpec(
        NotificationType.data_changed,
        "Видимость и удаление данных",
        "Личные данные",
        SECURITY,
    ),
    TypeSpec(
        NotificationType.data_access,
        "Просмотр и выгрузка данных",
        "Личные данные",
        QUIET,
    ),
    TypeSpec(
        NotificationType.access_request,
        "Запросы доступа к данным",
        "Личные данные",
        QUIET,
    ),
    TypeSpec(
        NotificationType.collective_policy,
        "Политика данных коллектива",
        "Коллективы",
        QUIET,
    ),
    TypeSpec(
        NotificationType.collective_onboarding,
        "Вступление в коллектив",
        "Коллективы",
        QUIET,
    ),
    TypeSpec(
        NotificationType.collective_membership,
        "Состав и руководство",
        "Коллективы",
        QUIET,
    ),
    TypeSpec(
        NotificationType.event_attendance, "Новые мероприятия", "Мероприятия", QUIET
    ),
    TypeSpec(
        NotificationType.collective_reminder,
        "Напоминания руководителя",
        "Коллективы",
        QUIET,
    ),
    TypeSpec(NotificationType.other, "Другое", "Другое", QUIET),
)

OTHER: str = NotificationType.other
_BY_KEY = {spec.key: spec for spec in SPECS}

Cells = Mapping[tuple[str, TransportTypeEnum], bool]


def get(key: str) -> TypeSpec | None:
    return _BY_KEY.get(key)


def resolve(key: str) -> TypeSpec:
    return _BY_KEY.get(key) or _BY_KEY[OTHER]


def effective(
    spec: TypeSpec, transports: Iterable[TransportTypeEnum], stored: Cells
) -> dict[TransportTypeEnum, bool]:
    return {
        transport: stored.get((spec.key, transport), transport in spec.defaults)
        for transport in transports
    }
