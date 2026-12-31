"""Phase 7 person ETL — legacy masters -> unified Person (preview-first).

Sources (the three human masters; suppliers stay their own master and
cash-flow parties are counterparty *names*, not people — see
FRESH_START_PHASE7_CUTOVER.md for the reasoning):

    hdc_worker         -> role 'worker'        (rate NOT copied:
                                                daily/hourly/sqft wages
                                                have different units; the
                                                legacy master stays the
                                                payroll source of truth)
    hdc_subcontractor  -> role 'subcontractor'
    hdc_office_staff   -> role 'office_staff'

Rules, mirroring the Data Health preview/approve pattern:

- **Preview writes nothing.** ``plan_migration()`` only reads.
- **Idempotent.** Provenance lives on the role row
  (``source_legacy_table``/``source_legacy_id``, migration 0003);
  re-running matches and skips. The DB unique index enforces it too.
- **Same human, one record.** A legacy row whose normalised name
  matches a person created by an earlier migration (same run or a
  previous one) attaches its role to that person instead of making a
  second record; every merge is listed in the plan for the owner's
  eyeball before applying. Natively-created Phase 2 persons are
  never auto-merged by name (two different people can share a name).
- **Nothing hidden.** Inactive legacy rows migrate too; their role
  lands with ``is_active=False`` instead of the person vanishing.
- **Legacy tables are never touched.** Applying only INSERTs into
  ``hdc_person`` / ``hdc_person_role`` in one transaction.
"""

from hdc.extensions import db
from hdc.models.office import OfficeStaff
from hdc.models.persons import Person, PersonRole
from hdc.models.subcontract import Subcontractor
from hdc.models.workforce import Worker

# (model, legacy table tag, unified role, trade attribute, phone attribute)
_SOURCES = (
    (Worker, 'hdc_worker', 'worker', 'role_type', None),
    (Subcontractor, 'hdc_subcontractor', 'subcontractor',
     'work_type', 'phone'),
    (OfficeStaff, 'hdc_office_staff', 'office_staff',
     'role_type', 'phone'),
)


def _norm_name(name):
    return ' '.join(str(name or '').split()).lower()


def _is_active(row):
    return True if row.active_status is None else bool(row.active_status)


def _row_payload(row, trade_attr, phone_attr):
    return {
        'name': (row.name or '').strip(),
        'phone': (getattr(row, phone_attr) if phone_attr else None),
        'trade': (getattr(row, trade_attr, None) or None),
        'is_active': _is_active(row),
    }


def plan_migration():
    """Read-only preview of the ETL. Returns (summary, actions).

    ``actions`` is the executable plan ``apply_migration`` consumes:
    a list of dicts — ``create_person`` (with its first role payload)
    or ``add_role`` (to a person id, or to a to-be-created person
    keyed by normalised name within this same run).
    """
    tagged = {(r.source_legacy_table, r.source_legacy_id): r
              for r in PersonRole.query
              .filter(PersonRole.source_legacy_table.isnot(None)).all()}
    # Persons already created by migration (any tagged role): the only
    # ones eligible for name-merge.
    tagged_person_ids = {r.person_id for r in tagged.values()}
    by_name = {}
    for person in Person.query.filter(Person.id.in_(tagged_person_ids)).all() \
            if tagged_person_ids else []:
        by_name.setdefault(_norm_name(person.name), person.id)

    summary = {
        'sources': {},
        'persons_to_create': 0,
        'roles_to_add': 0,
        'already_migrated': 0,
        'inactive_roles': 0,
        'merges': [],
    }
    actions = []

    for model, table, role, trade_attr, phone_attr in _SOURCES:
        rows = model.query.order_by(model.id.asc()).all()
        stats = {'examined': len(rows), 'new_persons': 0,
                 'roles_added': 0, 'already': 0, 'inactive': 0}
        for row in rows:
            if (table, row.id) in tagged:
                stats['already'] += 1
                summary['already_migrated'] += 1
                continue
            payload = _row_payload(row, trade_attr, phone_attr)
            role_payload = {
                'role': role,
                'trade': payload['trade'],
                'is_active': payload['is_active'],
                'source_legacy_table': table,
                'source_legacy_id': int(row.id),
            }
            key = _norm_name(payload['name'])
            if key in by_name:
                target = by_name[key]
                actions.append({'action': 'add_role',
                                'person_ref': target,
                                'phone': payload['phone'],
                                'role': role_payload,
                                'source_name': payload['name']})
                summary['merges'].append({
                    'name': payload['name'],
                    'from_table': table,
                    'from_id': int(row.id),
                    'role': role,
                })
                stats['roles_added'] += 1
                summary['roles_to_add'] += 1
            else:
                actions.append({
                    'action': 'create_person',
                    'name': payload['name'],
                    'phone': payload['phone'],
                    'name_key': key,
                    'role': role_payload,
                })
                by_name[key] = ('new', key)
                stats['new_persons'] += 1
                summary['persons_to_create'] += 1
            if not payload['is_active']:
                stats['inactive'] += 1
                summary['inactive_roles'] += 1
        summary['sources'][table] = stats
    return summary, actions


def apply_migration():
    """Execute the plan in ONE transaction. Returns the plan summary.

    Idempotent: re-running after a successful apply finds every row
    tagged and creates nothing. Legacy tables are read, never written.
    """
    summary, actions = plan_migration()
    created = {}  # name_key -> Person

    def _person_for(ref):
        if isinstance(ref, tuple):  # ('new', key) created this run
            return created[ref[1]]
        return db.session.get(Person, int(ref))

    for action in actions:
        if action['action'] == 'create_person':
            person = Person(name=action['name'],
                            phone=action['phone'] or None)
            db.session.add(person)
            db.session.flush()
            created[action['name_key']] = person
            db.session.add(PersonRole(person_id=person.id,
                                      **action['role']))
        else:
            person = _person_for(action['person_ref'])
            if person is None:
                continue
            if not person.phone and action.get('phone'):
                person.phone = action['phone']
            db.session.add(PersonRole(person_id=person.id,
                                      **action['role']))
    db.session.commit()
    return summary
