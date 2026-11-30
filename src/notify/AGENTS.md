# Notify service

Read with the root `AGENTS.md`, which holds the cross-service conventions. Design notes: `ROADMAP.md`, `TECH_TASK.md`.

## Notify preferences

- **A user picks channels per notification type** (`GET/PATCH /notify/v2/preferences/my`, `service/preference.py`):
  `notification_preference` holds one cell per type and channel, a missing cell is the type's default
  (`notify/kinds.py`: label, group, default channels). A new channel is off unless a type lists it. Every type keeps at
  least one channel on (422 `NOTIFY_TYPE_WITHOUT_CHANNEL`); email is on by default only for the security types.
  `notification_settings.fallback_email` (the user's choice) sends one email when no enabled channel delivered.
- **A type is `NotificationRequest.type`**, else `KIND_TYPES` of `data["kind"]` (`core/enum/notify.py`), else
  `event.attendance` for the attendance category, else `other`; a producer that sets a known `kind` needs nothing more.
  A new type is a `NotificationType` value, its `KIND_TYPES` entries and a `TypeSpec`: at start `sync_types` registers it
  in `notification_type` and copies every user's `other` row into it. v1 `/preferences/my` is a projection: a channel is
  on when any type has it, a v1 PUT switches a channel in every type and leaves email alone.
- **A channel has a family and a state.** `BaseTransport.family` is `email`, `push` or `messenger` (every bot
  platform is its own transport and its own column of the matrix, the UI groups them as «Мессенджеры»); the matrix
  reports `state` per channel: `connected`, `not_connected`, or `broken` when its only clients reported a lasting
  failure. The bot's `forbidden` (a blocked bot) is such a failure (`LASTING_FAILURES`, `client.failure`): dispatch
  skips the client (`get_working`), registering the same endpoint again clears it. A new platform is a transport with
  `family = messenger` and, in the frontend, an entry of `LINKERS` (`composables/useMessengerLink.ts`).
- **Every type keeps a connected channel on**: a patch that touches a type and leaves it no enabled `connected`
  channel is 422 `NOTIFY_TYPE_WITHOUT_CONNECTED_CHANNEL` (`_check_reachable`); a row nobody touches keeps whatever it
  had, the UI marks it «Не дойдёт». The UI switches a channel in every type at once («Все виды», `columnChange`) and
  leaves out the types the rule would refuse. A broken channel is not a checklist item.
