from functools import lru_cache
from logging import getLogger
from os import environ

from aiogram.enums import ParseMode
from dotenv import load_dotenv
from pydantic import (
    EmailStr,
    Field,
    Secret,
    ValidationInfo,
    field_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.enum.config import DBManagerType, TgBotFeedType
from core.utils.get_version import get_version

load_dotenv()

logger = getLogger(__name__)


class Settings(BaseSettings):
    """
    Application settings class.

    This class loads settings from environment variables and the .env file.
    It is used to manage application configuration parameters.
    """

    MONOLITH: bool = False

    IN_MEMORY_BROKER: bool = False

    GEO_LIVE_FETCH: bool = True
    """Whether geo.service.live_fetch may make live Overpass requests for
    addresses outside any bulk-imported city. Off in tests (see
    tests/conftest.py) so a search near an uncovered point never makes a
    real network call."""

    GEO_OVERPASS_MIRRORS: str | None = None
    """Comma-separated Overpass mirror names (see geo.bootstrap.sources.
    MIRRORS) or full URLs, tried in rotation by geo.service.live_fetch and
    by geo.bootstrap.run's --servers default. Unset uses the built-in
    DEFAULT_MIRRORS pool. Example: 'z,main,http://my-mirror:8080/api/interpreter'."""

    GEO_EXTERNAL_SEARCH: bool = True
    """Whether geo's v2 search may ask an external geocoder when the local
    database has too few matches. Off in tests (see tests/conftest.py)."""

    GEO_PHOTON_URL: str = "https://photon.komoot.io"
    """Base URL of the Photon instance behind that search. The public one is
    fair-use only; point this at a self-hosted instance for real traffic."""

    GEO_EXTERNAL_TIMEOUT: float = 2.0
    """Seconds a search waits for the external geocoder before answering
    with local results only."""

    GEO_EXTERNAL_RATE: float = 1.0
    """Requests per second geo may send to the external geocoder, all users
    together and per process; a cached answer costs nothing. 0 means no limit.
    The public Photon is fair-use: a burst past this is answered locally."""

    GEO_EXTERNAL_BURST: int = 6
    """How many requests may go out at once before GEO_EXTERNAL_RATE applies."""

    GEO_OVERPASS_SEARCH: bool = False
    """Whether a search that Photon could not answer also asks Overpass for the
    street and house near the point. Off by default: the public mirrors are
    slow and flaky, and the answer needs a point."""

    GEO_OVERPASS_SEARCH_TIMEOUT: float = 5.0
    """Seconds that Overpass search may take before it counts as a timeout."""

    ADMIN_EMAIL: EmailStr | None = None

    APP_NAME: str = "Simple App"
    """Name of the FastAPI application that will be displayed in places such as
    Swagger."""

    APP_HOST: str
    """Host of the application that will be displayed in places such as Swagger."""

    FRONTEND_URL: str = "https://aef.czertilla.ru"
    """Base URL of the user-facing frontend. Used to build event page links
    (e.g. in ICS calendar feeds: ``{FRONTEND_URL}/events/{event_id}``)."""

    DISPLAY_TIMEZONE: str | None = None
    """IANA zone (e.g. ``Europe/Moscow``) for the wall-clock time in Telegram texts
    when a stage has no usable zone of its own; unset keeps the zone of the value
    (UTC for stored times)."""

    EVENT_NOTIFY_TRIGGER_STATUSES: list[str] = ["active"]
    """Event status names that trigger 'mark your attendance' notifications when
    an attendance becomes tied to such an event."""

    DB_DBMS: DBManagerType = DBManagerType.__default__  # pyright: ignore[reportAssignmentType]
    """Type of database management system used (e.g., sqlite, postgres)."""

    DB_NAME: str = "simple-app"
    """Name of the database used."""

    DB_USER: str | None = None
    """Username for connecting to the database (required for PostgreSQL)."""

    DB_PASS: str | None = None
    """Password for the database user (required for PostgreSQL)."""

    DB_HOST: str | None = None
    """Hostname or IP address of the database server (required for PostgreSQL)."""

    DB_PORT: str | None = None
    """Port number on which the database server is running
    (required for PostgreSQL)."""

    DB_SSL: bool | None = None
    """Postgres SSL negotiation: None keeps asyncpg's default (try SSL, fall
    back to plaintext), True requires SSL, False disables the SSL probe
    entirely. Set False locally if that probe intermittently resets the
    connection (seen on some Windows setups with a local proxy/firewall)."""

    S3_URL: str = "https://s3.twcstorage.ru"

    S3_BUCKET_NAME: str

    S3_ACCESS_KEY: Secret[str]

    S3_SECRET_KEY: Secret[str]

    MONGO_URL: str = "mongodb://mongo:27017"
    """MongoDB connection URL for Docker containers."""

    REDIS_URL: str = "redis://localhost:6379"
    """URL for connecting to the Redis server (required for Redis)."""

    KAFKA_HOST: str = "localhost"
    """Hostname or IP address of the Kafka server."""

    KAFKA_PORT: str = "9092"
    """Port number on which the Kafka server is running."""

    KAFKA_CONSUMER_GROUP: str | None = None
    """Default consumer group injected into ``KafkaRouter`` subscribers when set.
    Unset preserves faststream's per-subscriber default (no shared group)."""

    KAFKA_SECURITY_PROTOCOL: str | None = None
    """aiokafka security protocol (``SSL``). Unset → ``PLAINTEXT``."""

    KAFKA_SSL_CA: str | None = None
    """Path to the CA certificate (PEM) that signed the Kafka broker's TLS
    certificate. Enables TLS when set."""

    KAFKA_SSL_CERT: str | None = None
    """Path to the client certificate (PEM) for mutual TLS (Kafka mTLS)."""

    KAFKA_SSL_KEY: str | None = None
    """Path to the client private key (PEM) for mutual TLS."""

    KAFKA_SSL_KEY_PASSWORD: str | None = None
    """Password of the client private key, when encrypted."""

    KAFKA_SSL_CHECK_HOSTNAME: bool = True
    """Verify the broker's hostname against its TLS certificate."""

    KAFKA_SASL_MECHANISM: str | None = None
    """SASL mechanism (``PLAIN``, ``SCRAM-SHA-256``, ``SCRAM-SHA-512``). Set together
    with KAFKA_SASL_USERNAME/PASSWORD to authenticate instead of/on top of TLS."""

    KAFKA_SASL_USERNAME: str | None = None
    """SASL username. When set, enables SASL auth (over TLS unless
    KAFKA_SECURITY_PROTOCOL is explicitly SASL_PLAINTEXT)."""

    KAFKA_SASL_PASSWORD: Secret[str] | None = None
    """SASL password."""

    PASS_SECRET: Secret[str] = "SECRET"  # pyright: ignore[reportAssignmentType]
    """The default is public: ``AppContextManager`` warns while it is in use."""

    AUTH_COOKIE_MAX_AGE: int = 3600
    AUTH_COOKIE_NAME: str = "auth"

    ACCESS_TOKEN_EXPIRE_SECONDS: int = 900
    REFRESH_TOKEN_EXPIRE_SECONDS: int = 604800

    REFRESH_COOKIE_NAME: str = "refresh"
    SESSION_COOKIE_NAME: str = "session"
    AUTH_COOKIE_DOMAIN: str | None = None
    AUTH_COOKIE_SAMESITE: str = "strict"
    AUTH_COOKIE_SECURE: bool = True

    RSA_PRIVATE_KEY_PATH: str = "rsa_private.pem"
    RSA_PUBLIC_KEY_PATH: str = "rsa_public.pem"
    """Pair of `user`: it signs access tokens, the rest verify with the public key."""

    PROFILE_RSA_PRIVATE_KEY_PATH: str = "profile_rsa_private.pem"
    PROFILE_RSA_PUBLIC_KEY_PATH: str = "profile_rsa_public.pem"
    """Pair of `profile`: it signs invitations, `user` verifies with the public key.
    Only `profile` may hold the private key."""

    INVITE_TOKEN_LIFETIME: int = 604800

    LINK_COOLDOWN_HOURS: int = 48
    """After the link of an account with its person changes, the owner cannot open
    the visibility of their data wider for this long; 0 turns the pause off."""

    KEY_PROVIDER: str | None = None
    """Where `profile` keeps the keys that wrap the keys of personal data: `local`
    or `vault` (`aws`, `gcp`, `yc`, `azure` are not implemented). Required by
    `profile`; there is no default."""
    KEY_PROVIDERS_READ: list[str] = []
    """Other providers kept configured only to unwrap the keys they wrapped, while
    the keys move to `KEY_PROVIDER`."""
    LOCAL_KEK_DIR: str | None = None
    """Directory with the key files `kek.v1`, `kek.v2`, ... (32 random bytes each,
    mode 0400, outside the data, the image and the repository)."""
    LOCAL_KEK_ACTIVE: int = 1
    LOCAL_KEK_PASSPHRASE_FILE: str | None = None
    """When set, the key files are sealed with this passphrase (Argon2id)."""
    VAULT_ADDR: str | None = None
    VAULT_NAMESPACE: str | None = None
    VAULT_CA_FILE: str | None = None
    VAULT_TRANSIT_MOUNT: str = "transit"
    VAULT_TRANSIT_KEY: str = "profile-kek"
    VAULT_AUTH_METHOD: str = "approle"
    VAULT_AUTH_MOUNT: str | None = None
    VAULT_APPROLE_ROLE_ID_FILE: str | None = None
    VAULT_APPROLE_SECRET_ID_FILE: str | None = None
    VAULT_K8S_ROLE: str | None = None
    VAULT_K8S_TOKEN_FILE: str = "/var/run/secrets/kubernetes.io/serviceaccount/token"
    VAULT_TIMEOUT_SECONDS: float = 2.0
    DEK_CACHE_MAX: int = 256
    DEK_CACHE_TTL_SEC: int = 60
    """Unwrapped data keys kept in memory; 0 keeps none."""
    KMS_UNWRAP_CONCURRENCY: int = 8

    MIGRATION_BATCH_SIZE: int = 100
    MIGRATION_SLEEP_MS: int = 50
    """Batch and pause of the key jobs (`python -m profile.manage.keys`), so they
    do not crowd out the work of a small host."""

    COMMENT_MIN_LEN: int = 10
    COMMENT_MAX_LEN: int = 500
    """Bounds of the comment of an access request, after trimming."""
    GRANT_MAX_TTL_DAYS: int = 30
    ACCESS_REQUESTS_PER_HOUR: int = 10
    ACCESS_EXPORTS_PER_HOUR: int = 30
    """Per account and process: how many access requests and exports it may make
    in an hour."""
    POLICY_VERSIONS_PER_HOUR: int = 10
    CONSENT_REVEALS_PER_HOUR: int = 120
    """Per account and process: how many versions of a collective policy a leader
    may publish and how many single fields of members it may open in an hour; the
    export of a policy shares `ACCESS_EXPORTS_PER_HOUR`."""

    PROFILE_OUTBOX_BATCH_SIZE: int = 100
    PROFILE_OUTBOX_POLL_INTERVAL_SECONDS: float = 2.0
    PROFILE_OUTBOX_MAX_ATTEMPTS: int = 8
    PROFILE_OUTBOX_RETRY_BASE_SECONDS: float = 30.0
    """Notifications of `profile` wait in a table until they are handed to `notify`;
    a failed hand-over is retried after this many seconds, doubling up to an hour."""

    ONBOARDING_TTL_DAYS: int = 30
    """An onboarding nobody answers closes as `expired` after this many days."""
    ONBOARDING_COOLDOWN_DAYS: int = 7
    """The side whose onboarding was declined, or who withdrew it, may open the
    same pair again only after this many days; the other side may at any time."""
    ONBOARDING_REQUESTS_PER_DAY: int = 5
    """Onboardings a person may open as a candidate in 24 hours."""
    ONBOARDING_INVITES_PER_DAY: int = 20
    """Invitations a collective may send in 24 hours."""
    ONBOARDING_MESSAGES_PER_HOUR: int = 20
    """Messages one side may write into one onboarding in an hour."""

    COLLECTIVE_PRESETS_PER_USER: int = 10
    """Presets a leader may publish; superusers have no limit. Checked only when
    one is made."""
    REMINDER_MANUAL_COOLDOWN_MINUTES: int = 60
    """The leader's bell sends the same reminder again only after this long."""
    AUTOMATION_POLL_SECONDS: float = 60.0
    """How often `event` looks for due reminders and status rules."""

    LIVE_HUB: str = "memory"
    """Where live updates meet their streams: `memory` (one process: the monolith or
    a service run with one worker) or `redis` (pub/sub over `REDIS_URL`, for several
    workers or replicas, and for `profile` reaching the streams of `event`)."""
    LIVE_HEARTBEAT_SECONDS: float = 15.0
    LIVE_STREAM_MAX_SECONDS: float = 600.0
    """A stream ends after this long and the client opens a new one with a new
    ticket, so a stream never outlives the account's right to it for long."""
    LIVE_TICKET_TTL_SECONDS: int = 60
    LIVE_STREAMS_PER_PERSON: int = 5

    MAX_PAGE_SIZE: int = 100
    """Maximum number of items to be displayed on a single page.
    Default is 100."""

    BOT_TG_TOKEN: str | None = None
    BOT_TG_USERNAME: str | None = None
    """Bot's ``@username`` (no ``@``), used to build
    ``t.me/<username>?start=...``
    deep links (e.g. account-linking)."""

    BOT_TG_PROXY: str | None = None
    BOT_PARSE_MODE: ParseMode = ParseMode.HTML
    BOT_TG_WEBHOOK: str = "/bot/v1/webhook/tg"
    BOT_TG_FEED_TYPE: TgBotFeedType = TgBotFeedType.__default__  # pyright: ignore[reportAssignmentType]
    BOT_TG_WEBHOOK_SECRET: Secret[str] | None = None
    """Checked against Telegram's ``X-Telegram-Bot-Api-Secret-Token`` header on
    incoming webhook requests when set. Unset disables the check (dev only)."""

    LOCALIZATION_CACHE_TTL: int = 3600
    LOCALIZATION_DEFAULT_LANG: str = "ru"
    LOCALIZATION_AVAILABLE: bool = True

    DEV_ID_LIST: list[int] = [715648962]

    VERSION: str = Field(default_factory=get_version)
    """The version of this project, displays in messages and descripions"""

    model_config = SettingsConfigDict(env_file=environ, extra="ignore")  # pyright: ignore[reportArgumentType]
    """Configuration for Pydantic settings,
    defining how environment variables are loaded."""

    @field_validator("DB_USER", "DB_PASS", "DB_HOST", "DB_PORT", mode="before")
    @classmethod
    def check_postgres_fields(
        cls, value: str | None, info: ValidationInfo
    ) -> str | None:
        """
        Ensures that PostgreSQL-related fields are set when
        DB_DBMS is 'postgres'.

        Raises:
            ValueError: If a required PostgreSQL field is missing.
        """
        if info.data.get("DB_DBMS") == DBManagerType.postgres and not value:
            raise ValueError(
                f"{info.field_name} is required when DB_DBMS is set to 'postgres'"
            )
        return value


@lru_cache
def getSettings[T](settings_class: type[T] = Settings) -> T:  # noqa: N802  # imported by every service config
    """
    Returns a cached instance of the application settings.

    This function ensures that the settings are only loaded once and then reused.

    Returns:
        Settings: The application settings instance.
    """
    setting = settings_class()
    return setting


settings: Settings = getSettings()
