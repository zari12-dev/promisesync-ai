"""Import every model here so SQLAlchemy and Alembic can see all tables."""

from app.models.audit_event import AuditEventRecord
from app.models.deal import DealRecord
from app.models.decision import DecisionRecord
from app.models.invoice import InvoiceLineRecord, InvoiceRecord
from app.models.purchase_order import PurchaseOrderRecord
from app.models.user import UserRecord, UserSessionRecord

__all__ = [
    "AuditEventRecord",
    "DealRecord",
    "DecisionRecord",
    "InvoiceLineRecord",
    "InvoiceRecord",
    "PurchaseOrderRecord",
    "UserRecord",
    "UserSessionRecord",
]
