---
name: new-notification-type
description: Add a notification type (a row of the user's type × channel matrix in notify) and send it from a service. Use when a service starts sending a new kind of notification.
---

# New notification type

Rules: `src/notify/AGENTS.md`.

1. A `NotificationType` value in `core/enum/notify.py`.
2. Its `KIND_TYPES` entries when producers set `data["kind"]`; otherwise the producer sets
   `NotificationRequest.type`.
3. A `TypeSpec` in `notify/kinds.py`: label (plain Russian), group, default channels. Email is a
   default only for security types; a channel not listed is off.
4. Nothing else: at start `sync_types` registers it in `notification_type` and copies every user's
   `other` row into it (also run before a user's matrix is saved).
5. `profile` sends through `notification_outbox`, never straight to the broker; others call
   `send_notification` after their commit.
6. A test that the type resolves (`tests/notify/test_integration_dispatch.py`).
