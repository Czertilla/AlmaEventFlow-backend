# User service

Read with the root `AGENTS.md`, which holds the cross-service conventions. The client side of the settings sync is in `frontend/AGENTS.md`.

## User

- **Client settings are synced per account**: `GET/PATCH /user/v2/users/me/settings` (v2, so v1 stays
  frozen), one row per user in `user_settings` (`data` JSONB, `revision`, `ON DELETE CASCADE`). The
  client owns the names and the values; the server only bounds them (name `^[A-Za-z][A-Za-z0-9_.:-]{0,63}$`,
  at most 64 names per request, 16 KiB for the whole document, else 413 `SETTINGS_TOO_LARGE`).
  `PATCH` is a JSON merge patch over the top-level names (`null` removes one) under a row lock
  (`SettingsRepo.lock_for_user`: an `ON CONFLICT DO NOTHING` insert, then `SELECT ... FOR UPDATE`), so
  two devices changing different settings never overwrite each other and parallel first writes cannot
  both insert. A patch that changes nothing leaves `revision` as it was; `GET` of an account with none
  is `{values: {}, revision: 0}` without writing a row.
