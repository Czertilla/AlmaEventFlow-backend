from dataclasses import dataclass

from core.enum.notify import ChannelFamily, ChannelState, TransportTypeEnum


@dataclass(frozen=True, slots=True)
class PreferenceItemDTO:
    transport: TransportTypeEnum
    is_enabled: bool


@dataclass(frozen=True, slots=True)
class PreferencesDTO:
    preferences: list[PreferenceItemDTO]


@dataclass(frozen=True, slots=True)
class PreferencesUpdateDTO:
    preferences: list[PreferenceItemDTO]


@dataclass(frozen=True, slots=True)
class CellDTO:
    type: str
    transport: TransportTypeEnum
    is_enabled: bool


@dataclass(frozen=True, slots=True)
class ChannelDTO:
    transport: TransportTypeEnum
    label: str
    family: ChannelFamily
    is_available: bool
    state: ChannelState


@dataclass(frozen=True, slots=True)
class TypePreferenceDTO:
    key: str
    label: str
    group: str
    channels: list[PreferenceItemDTO]
    essential: bool = False


@dataclass(frozen=True, slots=True)
class PreferenceMatrixDTO:
    types: list[TypePreferenceDTO]
    channels: list[ChannelDTO]
    fallback_email: bool


@dataclass(frozen=True, slots=True)
class PreferenceMatrixPatchDTO:
    cells: list[CellDTO]
    fallback_email: bool | None = None
