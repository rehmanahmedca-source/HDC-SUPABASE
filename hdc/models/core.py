"""Small core models that predate the domain-module split."""

from hdc.extensions import db
from hdc.utils.dates import _pkt_now_naive


class RuntimeFlag(db.Model):
    """Persistent one-time migration/seed markers used by the bootstrap."""

    __tablename__ = 'hdc_runtime_flag'

    key = db.Column(db.String(80), primary_key=True)
    value = db.Column(db.Text, nullable=True)
    updated_at = db.Column(db.DateTime, default=_pkt_now_naive,
                           onupdate=_pkt_now_naive, nullable=True)
