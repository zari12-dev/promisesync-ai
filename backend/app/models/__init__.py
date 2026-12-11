"""Import every model here so SQLAlchemy and Alembic can see all tables."""

from app.models.audit_event import AuditEventRecord
from app.models.connection import ConnectionRecord, OAuthStateRecord
from app.models.access_request import AccessRequestRecord
from app.models.deal import DealRecord
from app.models.email_token import EmailTokenRecord
from app.models.document import DocumentRecord
from app.models.decision import DecisionRecord
from app.models.invoice import InvoiceLineRecord, InvoiceRecord
from app.models.login_attempt import LoginAttemptRecord
from app.models.meeting import MeetingRecord
from app.models.watcher_token import WatcherTokenRecord
from app.models.organisation import OrganisationRecord
from app.models.purchase_order import PurchaseOrderLineRecord, PurchaseOrderRecord
from app.models.user import UserRecord, UserSessionRecord

__all__ = [
    "AuditEventRecord",
    "ConnectionRecord",
    "AccessRequestRecord",
    "DealRecord",
    "EmailTokenRecord",
    "DocumentRecord",
    "OAuthStateRecord",
    "DecisionRecord",
    "InvoiceLineRecord",
    "WatcherTokenRecord",
    "InvoiceRecord",
    "LoginAttemptRecord",
    "MeetingRecord",
    "OrganisationRecord",
    "PurchaseOrderLineRecord",
    "PurchaseOrderRecord",
    "UserRecord",
    "UserSessionRecord",
]
