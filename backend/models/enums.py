"""Domain enumerations shared across models and schemas.

All enums inherit from ``str`` so they serialize cleanly to JSON and read
naturally in the database.
"""

from enum import Enum

from sqlalchemy import Enum as SAEnum


def pg_enum(enum_cls: type[Enum], name: str) -> SAEnum:
    """Build a native PostgreSQL enum that persists member *values*.

    By default SQLAlchemy stores a Python enum by member *name* (uppercase).
    We override that so the database labels match the lowercase ``.value`` used
    throughout the API and migrations.
    """
    return SAEnum(
        enum_cls,
        name=name,
        values_callable=lambda cls: [member.value for member in cls],
        native_enum=True,
    )


class EngagementType(str, Enum):
    """The kind of assessment being performed."""

    WEB_APP = "web_app"
    MOBILE_APP = "mobile_app"
    API = "api"
    EXTERNAL_NETWORK = "external_network"
    INTERNAL_NETWORK = "internal_network"
    CLOUD = "cloud"
    WIRELESS = "wireless"
    THICK_CLIENT = "thick_client"
    SOCIAL_ENGINEERING = "social_engineering"
    PHYSICAL = "physical"
    RED_TEAM = "red_team"


class EngagementStatus(str, Enum):
    """Lifecycle state of an engagement."""

    PLANNING = "planning"
    ACTIVE = "active"
    ON_HOLD = "on_hold"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class AppComplexity(str, Enum):
    """Relative complexity of the target, used to weight coverage goals."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Priority(str, Enum):
    """Severity/priority scale for test cases and coverage items."""

    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class CoverageStatus(str, Enum):
    """Progress of a single test case within an engagement."""

    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    BLOCKED = "blocked"
    NOT_APPLICABLE = "not_applicable"


class UserRole(str, Enum):
    """A user's *global* role on the instance — what they are, not what they may
    do on any single engagement (that is per-engagement membership/management,
    kept deliberately separate; see :class:`EngagementMember`).

    - ``ROOT`` — the single, permanent top authority. Has every admin capability
      plus the exclusive right to assign/revoke the ``admin`` role. Exactly one
      exists for the life of the instance; its identity is immutable and it is
      created/recovered only via the host CLI — never over the network.
    - ``ADMIN`` — instance management; cannot create/assign admins and cannot
      change its own role.
    - ``LEAD`` — may create engagements; otherwise sees only engagements they
      created or are a member of.
    - ``CONSULTANT`` — works only on engagements they are a member of; manages
      nothing. The least-privileged default.
    """

    ROOT = "root"
    ADMIN = "admin"
    LEAD = "lead"
    CONSULTANT = "consultant"


class CredentialType(str, Enum):
    """Authentication mechanism backing a credential.

    Only ``LOCAL`` (argon2id password) is implemented now; ``OIDC`` exists so an
    external identity provider can be added later without remodelling.
    """

    LOCAL = "local"
    OIDC = "oidc"


class EngagementRole(str, Enum):
    """A user's descriptive role *within* a specific engagement.

    This is a label (who is the lead consultant on the job vs. a regular crew
    member); it is **not** the management-permission boundary. The right to
    manage members is carried separately by ``EngagementMember.is_manager`` so
    that "is a lead on the engagement" and "may administer the engagement" never
    get conflated — a lead added as a plain member does not manage anything
    until explicitly granted the manager right.
    """

    LEAD = "lead"
    MEMBER = "member"
