# Profile service

Read with the root `AGENTS.md`, which holds the cross-service conventions. This file is what is particular to `profile`.

## Profile

- **`profile` owns the link of an account with its person** (`person_account`: `person_id` primary
  key, unique `user_id`). `user` still signs the JWT (`sub`/`per` carry `person_id`) and every other
  service trusts it; `user` follows profile through the state event `person-link-changed`
  (`PersonLinkData`, `user/api/kafka/sub/link.py`, `UserService.apply_link`), which upserts its
  `person` projection, moves the person off another holder and announces `account.updated`. Profile
  reads the identity of the caller for personal data from its own table (`CallerPersonDep`,
  `RequiredPersonDep`); a JWT whose `per` disagrees makes it announce the link again (throttled,
  `PersonAccountService.announce`), and a person the token claims but profile has no link for is a
  409 `ACCOUNT_LINK_OUT_OF_SYNC`. The event goes out once per account, keyed by `user_id`
  (`on_person_link_changed`), so Kafka keeps the events of one account in order. `user` applies it
  asynchronously: after the first save of a profile the UI asks `GET /user/v1/users/me` until the
  account shows the person (`auth.refreshWhenLinked`, 3 s at most) and only then refreshes the token,
  or the new token would come without `per`.
- `user` asks profile for a link over `rpc.profile.link-account` (`LinkAccountRequest`; `replace` is
  the admin relink). Registration with an invite still succeeds when profile does not answer (the
  account stays unlinked, a warning is logged); the endpoints that need the link answer 503
  `PROFILE_SERVICE_UNAVAILABLE`. `POST /profile/v1/persons` is superuser-only and deleting a person
  announces the unlink first. **Run `python -m profile.bootstrap.links` once before profile serves**:
  it copies the links the user database already has; nothing runs it by itself.
- **An invitation is profile's**: `POST /profile/v2/persons/{person_id}/invite` (superuser) checks its
  own `person` and `person_account` (404 `PERSON_NOT_FOUND`, 400 `PERSON_ALREADY_HAS_ACCOUNT`). The token
  (a person id, RS256, `iss=profile`) is signed with `profile`'s own key pair and read with its public
  key by `core/utils/invite.py` (the algorithm is fixed on both sides). **A service that signs what
  another service verifies has its own RSA pair: the private key stays on its host, the verifiers get
  the public one** (`user`: `RSA_*_KEY_PATH` for access tokens, `profile`: `PROFILE_RSA_*_KEY_PATH` for
  invitations); a shared HMAC secret such as `USER_SECRET` is never the way to sign for someone else.
  `profile` checks its pair when it mounts its routers (`ensure_invite_keys`): the monolith makes the
  pair when there is none, outside the monolith a missing or half a pair stops the start; `user` outside
  the monolith needs the public key at start. In microservices mount the private key into `profile`
  only and the public one into `user`. A key that vanishes later is 503 `INVITE_SIGNING_NOT_CONFIGURED`
  and `user` accepts no invitation. `user` only redeems it: registration with `invite_token` and
  `POST /user/v1/users/me/link-invite` read it with the same helper, pre-check their own projections to
  fail before an account is made, and leave the authoritative link to `rpc.profile.link-account`. The
  old `POST /user/v1/users/invite` is gone; `PATCH /user/v1/users/{id}/person` (admin relink) is still
  `user`'s thin proxy over the same RPC.
- **Every change of the link is kept** in `person_account_history` (append-only; no FK, so a row
  outlives the person): the account (`user_id`), `old_person_id` and `new_person_id`, the `action`
  (`linked`, `replaced`, `unlinked`, derived from the two ids by `PersonLinkAction.of`), the `source`
  (`core.enum.profile.PersonLinkSource`: `own_profile`, `invite`, `admin`, `person_deleted`,
  `bootstrap`), `actor_id` (the account that asked, none for the system) and `created_at`. It is
  written in the transaction of the change by `PersonAccountHistoryRepo.record` (`_link`,
  `MyProfileService.create`, `PersonService.delete`, the bootstrap job), so a new code path that
  touches `person_account` must record too. `LinkAccountRequest` carries `source` and `actor_id`;
  `user` fills them (the account itself for an invite, the admin for a relink). A repeated request
  that changes nothing and a refused one leave no row. A trigger rejects `UPDATE` and `DELETE` of its
  rows (`TRUNCATE` and the owner of the table, who can drop the trigger, are not stopped). Superusers
  read it at `GET /profile/v2/account-links/history` (newest first; filters `user_id`, `person_id`,
  which matches either end of a change, `actor_id`, `action`, `source`, `created_at__gte|lte`). The
  history of access to sensitive data is meant to sit next to it.
- **The own profile is one aggregate**: `GET/POST/PUT /profile/v2/profiles/my` (`MyProfileWrite`,
  `MyProfileRead`, `service/my_profile.py`) writes person, profile, student card, diet, workplace and
  contacts in one transaction. A second `POST` is 403 `PROFILE_ALREADY_EXISTS`. `PUT` replaces: a
  contact that carries its `id` is kept, one left out is deleted, `student: null` removes the card.
  Every contact type has exactly one main contact (`main_flags`). The user's UI knows an account and a
  profile, never a person.
- **Reference find-or-create** (`POST /profile/v2/{universities,faculties,student-degrees,
  student-groups,diets,organizations}`, `service/reference.py`): a row is the same one when its
  normalised name is (`core.utils.names.normalize_name`, case-insensitive), a group within its
  faculty, a faculty within its university. University, faculty and organization belong to `org`, so
  profile asks it over `rpc.org.*` (`OrgRPC`, `org/api/kafka/sub/reference.py`) and projects the answer
  into its own `organization` table; `ensure_organizations` fetches a missing one lazily
  (`get-organization`). The UI sends its drafts only on submit, so an abandoned form leaves nothing.
  Any verified user may create them, except a degree: `student-degrees` is superuser-only, a profile
  only picks one (the administration sets them, later an integration with the university systems).
  The only dedupe is the name (no unique index): watch it for spam.
- **The student catalog is managed by superusers** at `/profile/v1/students/{degrees,groups}` (CRUD;
  reads are open to verified users). Names are normalised and unique (a degree by name, a group within
  its faculty: 409 `STUDENT_DEGREE_ALREADY_EXISTS`, `STUDENT_GROUP_ALREADY_EXISTS`), a degree that has
  groups and a group that has students are not deleted (409 `STUDENT_DEGREE_IN_USE`,
  `STUDENT_GROUP_IN_USE`), a missing one is 404 `STUDENT_DEGREE_NOT_FOUND` / `STUDENT_GROUP_NOT_FOUND`.
  The faculty of a group is projected from `org` as in the find-or-create (`StudentGroupUOW`,
  `ensure_organizations`). The new codes are not in the v1 OpenAPI (a released schema); the admin UI
  words them (`utils/apiErrors.ts`). The student detail routes are `/{student_id:uuid}`: registered
  before `degrees` and `groups`, a plain `{student_id}` swallowed `GET /students/degrees|groups` (422).
- The old `/my` endpoints stay: v1 for person, profile and contacts; the student card is read and written only
  through `/profile/v2/profiles/my`. Passports are the owner's (`/passports/my`) and superusers'. A passport's
  `expire_date` is optional (`/profile/v3/profiles/my`); the released v1 schema requires it, so the v1 passport
  endpoints see only passports that have one (`PassportService`, ADR 0007). A registry field a row may rightly lack
  is `may_be_absent`: `RegistryRowsRepo.filled` counts it once the row exists. The number is the one field a
  passport must have; its issuer, issue date and expiry are `may_be_absent` (not every passport carries them).
- **Sensitive fields are encrypted, and only `PersonalDataService` touches them**
  (`service/personal_data.py`, `profile/crypto`, `docs/adr/0003-encryption-of-personal-data.md`). A registry field with
  `encrypted=True` lives in `bytea` columns (checked at start) holding `[format][dek_version][nonce][AES-GCM]`, its AAD
  binds the value to table, column, person, row and both versions, and `Column.kind` (`text`, `date`, `bool`) says how
  the value is serialised. Every person has one data key in `person_key`, wrapped by the key ring: `KEY_PROVIDER`
  (`local`: `kek.v<N>` files in `LOCAL_KEK_DIR`, mode 0400, made by `python -m profile.crypto.keygen`; `vault`: Transit
  with AppRole or Kubernetes auth; there is no default and no fallback) wraps, `KEY_PROVIDERS_READ` only unwrap. A
  service writes such a row through `_seal(table, person_id, row_id, values)` (the row id must exist before the insert)
  and reads it through `_open(table, rows)`; it never decrypts, filters, searches or sorts by those columns itself,
  and no SQL can (the ciphertext is random). Any key or decryption failure is `503 PERSONAL_DATA_UNAVAILABLE` without
  the reason, which goes to the log as a code. The profile lifespan builds the ring and round-trips a key before it
  serves; `GET /profile/v2/health/keys` reports the providers. A new encrypted field is a registry entry plus a
  migration to `bytea` that refuses to run over existing values; nothing in the layer changes. Plaintext never goes to
  logs, exceptions or events.
- **Keys are maintained by `python -m profile.manage.keys`** (`service/key_maintenance.py`, ADR 0006,
  `docs/runbook/personal-data-keys.md`): `status [--retired <key_ref>]`, `rewrap --to <provider>` (moves the wrapped
  data keys under the current key of a provider, data untouched, resumable), `rotate-dek` (a new data key per person and
  its values sealed again, one transaction each; scheduling is cron's) and `destroy` (also
  `POST /profile/v2/persons/{id}/destroy-key` for superusers: deletes the rows whose encrypted value is required, nulls
  the optional ones, erases the wrapped key, journals `key_destroyed`, tells the person; new data gets the next key
  version). Reads lock `person_key` `FOR SHARE`, writes and these jobs `FOR UPDATE`, so a rotation is never half-seen.
  An encrypted `NOT NULL` column in a table whose row is the person itself is refused at start. The threat model is
  `docs/threat-model.md`.
- **Every disclosure of a sensitive field is journaled** (`sensitive_access_log`, append-only, ADR 0004). `_open`
  takes the `ViewerDTO` (`ViewerDep`) and, in the same transaction, writes one row per subject with the registry keys of
  the sensitive fields of the table and of the tables passed in `joined`; reading service methods therefore commit, and a
  journal that cannot be written means no answer. The owner's own reads are journaled (`via=self`, no notice); a
  superuser's read of someone else tells the subject through `notification_outbox`, at most once an hour per pair. A
  refused read of a known subject is `PersonalDataService.deny` (its own transaction, `action=denied`, `outcome` a code).
  A new endpoint or service method that returns a sensitive field takes a viewer and goes through `_open`, even when
  nothing is encrypted (a student card). The subject reads the journal at `GET /profile/v2/access-log/my`. A change of
  the account link by an invite or an administrator notifies the account (`notification_outbox.user_id`);
  `link_cooldown_left` is the pause after it.
- **A leader reaches the data of members only through an access request** (`/profile/v2/access-requests`,
  `/profile/v2/grants`, `service/access_request.py`, `service/grant.py`, ADR 0005). The leader of a confirmed
  collective (`rpc.event.collective-principal-check`, asked each time, no cache, a failure is
  `503 EVENT_SERVICE_UNAVAILABLE`) asks its active members (`rpc.event.collective-active-members`) for
  `grantable` fields with a comment; `access_request` and `access_request_field` never change (triggers),
  every member gets a `pending` `access_grant` and a notice. Only the subject answers (approve after the link
  cooldown, decline, revoke; `expired` is computed from `expires_at`). The export checks the grantee, the term,
  the fields and, again over RPC, the leader and the membership, journals a refusal as `denied` (without a
  subject when it is about the whole request) and hands out the active grants only, one record per stored
  row. It reads through the registry alone: a table's `Source` says how a row reaches its person, a column's
  `Reference` names the label of an id (`RegistryRowsRepo`, `PersonalDataService._read_fields`), so a new
  grantable field needs a registry entry and a source, nothing in the export. Requests and exports are limited
  per account and hour in the process (`ACCESS_REQUESTS_PER_HOUR`, `ACCESS_EXPORTS_PER_HOUR`).
- **A collective's standing access is a versioned policy the members agree to** (ADR 0007,
  `/profile/v3/collectives/{id}/...`, `service/collective_policy.py`, `service/consent_access.py`).
  `collective_policy`, `collective_policy_field` and `policy_consent` are append-only; a version keeps the
  text the member agrees to and its SHA-256, the consent keeps that hash and the user agent. Validity is
  one rule, `consent_rules.standing`: a consent counts when given no earlier than the membership's
  `activated_at` (from `rpc.event.collective-active-members`) and not followed by a revocation, which
  closes every version. The leader reads one field at a time (`.../members/{person_id}/data/{key}`) or the
  whole collective along the latest version (`.../policy-export`), every time re-checked over RPC and
  journaled with `via=consent` and `policy_id`. The access requests of ADR 0005 stay for one-off needs.
  Timestamps compared across transactions use `clock_timestamp()`, never `now()`.
- **Personal data is described once, in the registry, and read through one policy.**
  `profile/registry` lists every personal field the user sees or sets («ФИО», «Телефон», a passport number): a key,
  the columns it covers, and the audience range `audience_default/min/max` (`private` < `context` < `all_users`).
  A field whose widest audience is `private` is sensitive; an encrypted one can never be opened. `validate_registry()`
  runs when the routers mount and stops the start on a bad entry; `tests/profile/registry_released.json` keeps released
  keys and defaults, and a released key never goes away and never gets a wider default. `PersonalDataPolicy`
  (`profile/access`, `PolicyDep`) is the only place that answers «may this viewer see this field of that person»:
  self, then superuser, then the owner's audience (the stored setting or the field's default, kept within its range),
  later a grant. `decide` and `visible_subjects` work on a batch (one question to `event`, one to the organization
  projection per request). `context` means a shared collective, asked of `event` each time
  (`rpc.event.shared-collective-subjects`, active leaders and members only, no cache); when `event` does not answer
  `context` is refused and `all_users` still works, never a 503. The head of a university or a faculty
  (`organization.principal_id`, types in `UNIT_HEAD_TYPES`) has `all_users` as the default audience of the full name; the
  organizations announce their head, `python -m org.bootstrap.republish` brings the old ones. Hidden looks like missing:
  `GET /v1/persons/{id}` is `404 PERSON_NOT_FOUND` for a person the viewer may not see, and
  `POST /profile/v2/persons/names` answers every requested id, leaving the name out of a hidden or an unknown one. A
  router never queries models or repositories (`test_profile_layering.py`). `GET /v1/profiles` is superuser-only,
  `/profiles/{id}` and `/students/{id}` are for the owner and superusers (`policy.ensure_owner`); no endpoint hands
  another person's field other than the full name to a viewer yet, so the audience of the other fields has no reader.
  The invitation page names the invitee through `POST /profile/v2/invites/preview`, by the token alone. A new field is
  one registry entry (and a migration when its column is new); a new endpoint that returns a person's data goes through
  the policy, and one that returns a stranger's data to any signed-in user is a leak.
- **A field the person does not have is an answer too.** A registry field with `optional=True` (contacts,
  diet, workplace, the student card, the name in the passport) may be declared absent
  (`profile_field_absence`, `GET/POST /profile/v3/profiles/my/absent-fields`, `DELETE .../{field_key}`,
  `service/field_absence.py`); a policy's `todo` and consent state count a declared optional field as filled
  (`CollectivePolicyService._filled`), and the field carries `optional` down to the checklist. Saving the own
  profile without a student card declares the student fields, and a value that appears withdraws its
  declaration (`FieldAbsenceService._settle`, in the transaction of the save). The checklist fills every field
  in place (`FillFieldsTodo`: «Нет» beside an optional field, the «Я студент» switch of `profile/StudyFields`,
  shared with the profile form): it never sends the person to the form.
- **The owner's audience is a setting** (`GET/PUT/DELETE /profile/v2/visibility/my[/{field_key}]`,
  `service/visibility_settings.py`; superusers at `/profile/v2/persons/{id}/visibility`, `source=admin`).
  `person_field_visibility` keeps only what differs from the registry default (choosing the default deletes the row), and
  every change is a row of the append-only `person_field_visibility_history` in the same transaction. Widening beyond
  the effective audience is `409 VISIBILITY_COOLDOWN` for `LINK_COOLDOWN_HOURS` after the last change of the person in
  `person_account_history` (owners only); narrowing always works. A widening tells the owner through
  `notification_outbox`, written in the same transaction and handed to `notify` by `NotificationOutboxPublisher`
  (`ProfileContextManager`, also run by the monolith); a new notification of `profile` goes through that table, never
  straight to the broker. Append-only tables use the trigger function `append_only_guard()` for row changes and
  `TRUNCATE`. The settings page (`/visibility` in the frontend) is built from the answer alone.
