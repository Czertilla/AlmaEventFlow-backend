---
name: new-encrypted-field
description: Add a personal-data field to profile, encrypted or not - registry entry, migration, sealing and journaled reads, release guard. Use when a new personal field, a sensitive column or a grantable field is added to src/profile.
---

# New personal-data field

Rules behind each step are in `src/profile/AGENTS.md` and ADR 0003, 0004, 0006.

1. **Registry entry** in `profile/registry`: key, columns, `Column.kind` (`text`, `date`, `bool`),
   `audience_default/min/max`, `encrypted`, `optional`, `may_be_absent`, `grantable`; a table's `Source`
   when the row reaches its person in a new way, a `Reference` for an id with a label.
   `validate_registry()` stops the start on a bad entry.
2. **Released keys.** Add it to `tests/profile/registry_released.json` once released; a released key
   never goes away and never gets a wider default.
3. **Migration.** A new column, or for an encrypted field a migration to `bytea` that refuses to run
   over existing values. An encrypted `NOT NULL` column in a table whose row is the person is refused.
4. **Writes** go through `PersonalDataService._seal(table, person_id, row_id, values)`; the row id
   exists before the insert. **Reads** through `_open(table, rows)` with the `ViewerDTO`, `joined` for the
   tables read with it; the reading service method commits (the journal is written in its transaction).
5. Never decrypt, filter, search or sort by an encrypted column; plaintext never goes to logs,
   exceptions or events.
6. A new endpoint returning the field goes through `PersonalDataPolicy` and `_open`; one that returns a
   stranger's data to any signed-in user is a leak.
7. Nothing in the crypto layer, the export or the policy changes for a new field.
