import datetime
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, cast
from uuid import UUID

from event.dto.member_profile import MemberPersonDTO
from event.dto.role import RolePreviewDTO


class ReminderKind(StrEnum):
    ATTENDANCE = "attendance"
    CONSENT = "consent"
    FILL_FIELDS = "fill_fields"


class StatusAnchor(StrEnum):
    FIRST_STAGE_START = "first_stage_start"
    LAST_STAGE_END = "last_stage_end"


class StatusCondition(StrEnum):
    NONE = "none"
    HAS_LOCATION = "has_location"
    HAS_STAGES = "has_stages"
    ALL_MARKED = "all_marked"


class SortKey(StrEnum):
    ROLE = "role"
    NAME = "name"
    JOINED_AT = "joined_at"


class RoleDuplicates(StrEnum):
    FIRST = "first"
    EACH = "each"


class WithoutRole(StrEnum):
    FIRST = "first"
    LAST = "last"
    HIDDEN = "hidden"


class AutoStatus(StrEnum):
    DRAFT = "draft"
    PLANNED = "planned"
    ACTIVE = "active"
    ARCHIVED = "archived"


@dataclass(frozen=True, slots=True)
class ReminderRuleDTO:
    enabled: bool = False
    interval_hours: int = 24
    after_hours: int = 0


@dataclass(frozen=True, slots=True)
class StatusRuleDTO:
    from_status: AutoStatus
    to_status: AutoStatus
    anchor: StatusAnchor = StatusAnchor.FIRST_STAGE_START
    offset_minutes: int = 0
    condition: StatusCondition = StatusCondition.NONE


@dataclass(frozen=True, slots=True)
class MemberSortDTO:
    keys: list[SortKey] = field(default_factory=lambda: [SortKey.ROLE, SortKey.NAME])
    role_order: list[UUID] = field(default_factory=list[UUID])
    exclude_roles: list[UUID] = field(default_factory=list[UUID])
    duplicates: RoleDuplicates = RoleDuplicates.FIRST
    without_role: WithoutRole = WithoutRole.LAST
    reset_on_return: bool = False


@dataclass(frozen=True, slots=True)
class RemindersDTO:
    attendance: ReminderRuleDTO
    consent: ReminderRuleDTO
    fill_fields: ReminderRuleDTO

    def of(self, kind: ReminderKind) -> ReminderRuleDTO:
        rule: ReminderRuleDTO = getattr(self, kind.value)
        return rule

    def items(self) -> list[tuple[ReminderKind, ReminderRuleDTO]]:
        return [(kind, self.of(kind)) for kind in ReminderKind]


@dataclass(frozen=True, slots=True)
class CollectiveSettingsDTO:
    reminders: "RemindersDTO"
    status_rules: list[StatusRuleDTO]
    member_sort: MemberSortDTO


@dataclass(frozen=True, slots=True)
class CollectiveSettingsReadDTO:
    collective_id: UUID
    settings: CollectiveSettingsDTO
    revision: int
    can_manage: bool
    edited_at: datetime.datetime | None


DEFAULT_REMINDER_HOURS = {
    ReminderKind.ATTENDANCE: ReminderRuleDTO(interval_hours=24, after_hours=2),
    ReminderKind.CONSENT: ReminderRuleDTO(interval_hours=72),
    ReminderKind.FILL_FIELDS: ReminderRuleDTO(interval_hours=72),
}


class SettingsInvalidError(ValueError):
    pass


def defaults() -> dict[str, Any]:
    return {
        "reminders": {
            kind.value: {
                "enabled": rule.enabled,
                "interval_hours": rule.interval_hours,
                "after_hours": rule.after_hours,
            }
            for kind, rule in DEFAULT_REMINDER_HOURS.items()
        },
        "status_rules": [],
        "member_sort": {
            "keys": [SortKey.ROLE.value, SortKey.NAME.value],
            "role_order": [],
            "exclude_roles": [],
            "duplicates": RoleDuplicates.FIRST.value,
            "without_role": WithoutRole.LAST.value,
            "reset_on_return": False,
        },
    }


def merge_patch(target: Any, patch: Any) -> Any:
    """RFC 7386: an object merges key by key, `null` removes, anything else replaces."""
    if not isinstance(patch, Mapping):
        return patch
    patch_map = cast("Mapping[str, Any]", patch)
    result: dict[str, Any] = (
        dict(cast("Mapping[str, Any]", target)) if isinstance(target, Mapping) else {}
    )
    for key, value in patch_map.items():
        if value is None:
            result.pop(key, None)
        else:
            result[key] = merge_patch(result.get(key), value)
    return result


def _int(raw: Any, low: int, high: int, name: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or not low <= raw <= high:
        raise SettingsInvalidError(name)
    return raw


def _bool(raw: Any, name: str) -> bool:
    if not isinstance(raw, bool):
        raise SettingsInvalidError(name)
    return raw


def _enum[E: StrEnum](cls: type[E], raw: Any, name: str) -> E:
    try:
        return cls(raw)
    except ValueError as exc:
        raise SettingsInvalidError(name) from exc


def _uuids(raw: Any, name: str) -> list[UUID]:
    if not isinstance(raw, list) or len(cast("list[Any]", raw)) > 100:
        raise SettingsInvalidError(name)
    try:
        return list(dict.fromkeys(UUID(str(item)) for item in cast("list[Any]", raw)))
    except ValueError as exc:
        raise SettingsInvalidError(name) from exc


def parse(data: Mapping[str, Any]) -> CollectiveSettingsDTO:
    """The stored document over the defaults; anything out of bounds is an error."""
    doc = merge_patch(defaults(), data)
    reminders_raw = cast("Mapping[str, Any]", doc.get("reminders") or {})
    reminders: dict[ReminderKind, ReminderRuleDTO] = {}
    for kind in ReminderKind:
        raw = cast("Mapping[str, Any]", reminders_raw.get(kind.value) or {})
        reminders[kind] = ReminderRuleDTO(
            enabled=bool(raw.get("enabled", False)),
            interval_hours=_int(raw.get("interval_hours"), 1, 720, "interval_hours"),
            after_hours=_int(raw.get("after_hours", 0), 0, 720, "after_hours"),
        )
    rules_raw: Any = doc.get("status_rules") or []
    if not isinstance(rules_raw, list) or len(cast("list[Any]", rules_raw)) > 10:
        raise SettingsInvalidError("status_rules")
    rules: list[StatusRuleDTO] = []
    for raw in cast("list[Mapping[str, Any]]", rules_raw):
        from_status, to_status = raw.get("from_status"), raw.get("to_status")
        if from_status == to_status:
            raise SettingsInvalidError("status_rules")
        rules.append(
            StatusRuleDTO(
                from_status=_enum(AutoStatus, from_status, "from_status"),
                to_status=_enum(AutoStatus, to_status, "to_status"),
                anchor=_enum(
                    StatusAnchor, raw.get("anchor", "first_stage_start"), "anchor"
                ),
                offset_minutes=_int(
                    raw.get("offset_minutes", 0), -43200, 43200, "offset"
                ),
                condition=_enum(
                    StatusCondition, raw.get("condition", "none"), "condition"
                ),
            )
        )
    sort_raw = cast("Mapping[str, Any]", doc.get("member_sort") or {})
    keys_raw = sort_raw.get("keys")
    if not isinstance(keys_raw, list) or not 1 <= len(cast("list[Any]", keys_raw)) <= 3:
        raise SettingsInvalidError("keys")
    keys = [_enum(SortKey, key, "keys") for key in cast("list[Any]", keys_raw)]
    if len(set(keys)) != len(keys):
        raise SettingsInvalidError("keys")
    sort = MemberSortDTO(
        keys=keys,
        role_order=_uuids(sort_raw.get("role_order", []), "role_order"),
        exclude_roles=_uuids(sort_raw.get("exclude_roles", []), "exclude_roles"),
        duplicates=_enum(RoleDuplicates, sort_raw.get("duplicates"), "duplicates"),
        without_role=_enum(WithoutRole, sort_raw.get("without_role"), "without_role"),
        reset_on_return=_bool(
            sort_raw.get("reset_on_return", False), "reset_on_return"
        ),
    )
    return CollectiveSettingsDTO(
        reminders=RemindersDTO(
            **{kind.value: rule for kind, rule in reminders.items()}
        ),
        status_rules=rules,
        member_sort=sort,
    )


def dump(settings: CollectiveSettingsDTO) -> dict[str, Any]:
    return {
        "reminders": {
            kind.value: {
                "enabled": rule.enabled,
                "interval_hours": rule.interval_hours,
                "after_hours": rule.after_hours,
            }
            for kind, rule in settings.reminders.items()
        },
        "status_rules": [
            {
                "from_status": rule.from_status.value,
                "to_status": rule.to_status.value,
                "anchor": rule.anchor.value,
                "offset_minutes": rule.offset_minutes,
                "condition": rule.condition.value,
            }
            for rule in settings.status_rules
        ],
        "member_sort": {
            "keys": [key.value for key in settings.member_sort.keys],
            "role_order": [str(r) for r in settings.member_sort.role_order],
            "exclude_roles": [str(r) for r in settings.member_sort.exclude_roles],
            "duplicates": settings.member_sort.duplicates.value,
            "without_role": settings.member_sort.without_role.value,
            "reset_on_return": settings.member_sort.reset_on_return,
        },
    }


@dataclass(frozen=True, slots=True)
class SettingsViewerDTO:
    user_id: UUID
    person_id: UUID | None
    is_superuser: bool = False


@dataclass(frozen=True, slots=True)
class SettingsChangeDTO:
    revision: int
    created_at: datetime.datetime
    author_person_id: UUID | None
    by_superuser: bool
    preset_id: UUID | None
    preset_title: str | None
    before: CollectiveSettingsDTO
    after: CollectiveSettingsDTO


@dataclass(frozen=True, slots=True)
class SettingsHistoryDTO:
    collective_id: UUID
    items: list[SettingsChangeDTO]
    next_cursor: int | None


@dataclass(frozen=True, slots=True)
class PresetDTO:
    id: UUID
    title: str
    description: str | None
    data: dict[str, Any]
    author_label: str | None
    is_official: bool
    is_mine: bool
    created_at: datetime.datetime
    edited_at: datetime.datetime | None
    author_person_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class PresetFilterDTO:
    search: str | None = None
    mine: bool | None = None
    official: bool | None = None
    sections: list[str] = field(default_factory=list[str])


@dataclass(frozen=True, slots=True)
class PresetWriteDTO:
    title: str
    data: dict[str, Any]
    description: str | None = None
    author_label: str | None = None


@dataclass(frozen=True, slots=True)
class PresetPatchDTO:
    title: str | None = None
    description: str | None = None
    author_label: str | None = None
    data: dict[str, Any] | None = None
    is_official: bool | None = None
    fields_set: frozenset[str] = frozenset()


SECTIONS = frozenset({"reminders", "status_rules", "member_sort"})


def check_fragment(fragment: Mapping[str, Any]) -> None:
    """A patch or a preset: only known sections, and over the defaults it parses."""
    if not fragment or not set(fragment) <= SECTIONS:
        raise SettingsInvalidError("sections")
    parse(merge_patch(defaults(), fragment))


@dataclass(frozen=True, slots=True)
class ReminderTarget:
    person_id: UUID
    target_id: UUID | None
    label: str | None = None


@dataclass(frozen=True, slots=True)
class PendingSummaryDTO:
    collective_id: UUID
    event_id: UUID | None
    attendance: int
    consent: int | None
    fill_fields: int | None
    has_policy: bool
    cooldown_seconds: dict[ReminderKind, int]


@dataclass(frozen=True, slots=True)
class JoinedMemberDTO:
    id: UUID
    person: MemberPersonDTO
    is_active: bool
    roles: list[RolePreviewDTO]
    joined_at: datetime.datetime


@dataclass(frozen=True, slots=True)
class RosterRowDTO:
    member: JoinedMemberDTO
    role_id: UUID | None


@dataclass(frozen=True, slots=True)
class RosterQueryDTO:
    limit: int
    cursor: list[str] | None = None
    search: str | None = None
    member_ids: list[UUID] | None = None
    include_inactive: bool = True
    only_inactive: bool = False
    role_ids: list[UUID] | None = None
    with_roleless: bool = True
    declared_to: UUID | None = None
    not_declared_to: UUID | None = None
    period: "RosterPeriodDTO | None" = None


@dataclass(frozen=True, slots=True)
class RosterPeriodDTO:
    """Per-member counts of the places in a period; a former member without one is
    left out."""

    date_from: datetime.date
    date_to: datetime.date
    today: datetime.date
    statuses: tuple[str, ...]
    by_rate: bool = False


@dataclass(frozen=True, slots=True)
class JoinedRosterDTO:
    collective_id: UUID
    rows: list[RosterRowDTO]
    next_cursor: list[str] | None
