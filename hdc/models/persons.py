"""Unified Person master (Fresh Start Phase 2).

One human, one record, many roles — replacing the five parallel
person masters catalogued in PRD_FRESH_START.md (W1): Worker,
Subcontractor, OfficeStaff, CashFlowParty, SharedParty stay as the
legacy systems of record until the Phase 7 migration; new flows
create and reference Person rows here.

A Person carries contact basics once; each PersonRole says "this
human also works as a subcontractor / is paid as a party / supplies
us", with role-local facts (trade, rate) on the role row — so one
creation serves every later flow, and the person's Story (Phase 5)
shows all of it in one sequence.
"""

from hdc.extensions import db
from hdc.utils.dates import _pkt_now_naive

PERSON_ROLES = ('worker', 'subcontractor', 'office_staff', 'party', 'supplier')


class Person(db.Model):
    __tablename__ = 'hdc_person'

    id = db.Column(db.BigInteger, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(30))
    notes = db.Column(db.String(300))
    is_void = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=_pkt_now_naive)
    updated_at = db.Column(db.DateTime, default=_pkt_now_naive,
                           onupdate=_pkt_now_naive)

    roles = db.relationship(
        'PersonRole', backref='person', cascade='all, delete-orphan',
        order_by='PersonRole.role')


class PersonRole(db.Model):
    __tablename__ = 'hdc_person_role'
    __table_args__ = (
        db.UniqueConstraint('person_id', 'role', name='uq_person_role'),
        db.CheckConstraint(
            "role IN ('worker','subcontractor','office_staff','party','supplier')",
            name='ck_person_role_enum'),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    person_id = db.Column(db.BigInteger,
                          db.ForeignKey('hdc_person.id'), nullable=False,
                          index=True)
    role = db.Column(db.String(20), nullable=False)
    trade = db.Column(db.String(60))
    # Rate in paise (minor units) for the contexts that pay by rate —
    # money is integer minor units everywhere in the fresh-start core.
    rate_minor = db.Column(db.Integer)
    is_active = db.Column(db.Boolean, default=True)
    # Phase 7 provenance: which legacy master row this role migrated
    # from (migration 0003). NULL = created natively in this master.
    source_legacy_table = db.Column(db.String(30))
    source_legacy_id = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=_pkt_now_naive)


class ProjectTeamMember(db.Model):
    """A person assigned to a project's team (wizard step, Phase 2)."""

    __tablename__ = 'hdc_project_team'
    __table_args__ = (
        db.UniqueConstraint('project_id', 'person_id',
                            name='uq_project_team_member'),
    )

    id = db.Column(db.BigInteger, primary_key=True)
    project_id = db.Column(db.BigInteger,
                           db.ForeignKey('hdc_project.id'), nullable=False,
                           index=True)
    person_id = db.Column(db.BigInteger,
                          db.ForeignKey('hdc_person.id'), nullable=False,
                          index=True)
    role_on_project = db.Column(db.String(60))
    created_at = db.Column(db.DateTime, default=_pkt_now_naive)

    person = db.relationship('Person', backref='team_assignments')
