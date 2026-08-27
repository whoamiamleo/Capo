"""ORM models.

Importing this package registers every model on ``Base.metadata`` so that
Alembic autogeneration and SQLAlchemy mapper configuration see the full schema.
"""

from models.audit import AuditLogEntry
from models.coverage_item import CoverageItem, coverage_item_links
from models.credential import Credential
from models.email_verification import EmailVerificationToken
from models.engagement import Engagement
from models.engagement_member import EngagementMember
from models.instance_config import InstanceConfig
from models.methodology import Methodology
from models.notes_policy import NotesPolicyAcknowledgment
from models.password_reset import PasswordResetToken
from models.test_case import TestCase, test_case_chains
from models.user import User

__all__ = [
    "AuditLogEntry",
    "CoverageItem",
    "coverage_item_links",
    "Credential",
    "EmailVerificationToken",
    "Engagement",
    "EngagementMember",
    "InstanceConfig",
    "Methodology",
    "NotesPolicyAcknowledgment",
    "PasswordResetToken",
    "TestCase",
    "test_case_chains",
    "User",
]
