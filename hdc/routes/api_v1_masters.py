"""Fresh Start /api/v1 Masters (Phase 2): people, projects, materials.

- **Person** — one human, one record, many roles (worker /
  subcontractor / office_staff / party / supplier). Create once,
  with roles; every later flow (team assignment here, stock/money
  in Phases 3-4) references the same person.
- **Project wizard** — project + stages + team in ONE transaction,
  so a new site is set up in one sitting instead of four screens.
- **Material** — one list, category as a tag (find-or-create by name).
- **Supplier lifecycle** — detail / edit / void / restore on top of
  the Phase 1 list+create+story endpoints.

All writes are Void/Restore-only (no deletes), audit-logged, and
guarded by the api_common role presets. The legacy masters keep
working untouched (strangler pattern); migration is Phase 7.
"""

import re

from flask import request
from flask_login import current_user
from sqlalchemy import func

from hdc.extensions import db
from hdc.models.materials import MaterialCategory, MaterialV2, Supplier
from hdc.models.persons import PERSON_ROLES, Person, PersonRole, ProjectTeamMember
from hdc.models.projects import Project, Stage
from hdc.services.api_common import _require_read, _require_write, err, ok
from hdc.services.audit import log_action
from hdc.services.listing import apply_search, paginate_query, parse_pagination


# --------------------------------------------------------------------------
# Serializers + validation helpers
# --------------------------------------------------------------------------

def _person_dict(person):
    return {
        'id': person.id,
        'name': person.name,
        'phone': person.phone,
        'notes': person.notes,
        'is_void': bool(person.is_void),
        'roles': [
            {'role': r.role, 'trade': r.trade, 'rate_minor': r.rate_minor,
             'is_active': bool(r.is_active)}
            for r in person.roles],
    }


def _supplier_dict(supplier):
    return {
        'id': supplier.id,
        'name': supplier.name,
        'phone': supplier.phone,
        'email': supplier.email,
        'address': supplier.address,
        'status': supplier.status,
        'is_void': bool(supplier.is_void),
    }


def _parse_roles(raw):
    """Validate a roles payload -> (list_of_dicts, error_message)."""
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return None, 'roles must be a list.'
    seen, out = set(), []
    for entry in raw:
        if isinstance(entry, str):
            entry = {'role': entry}
        if not isinstance(entry, dict):
            return None, 'Each role must be a role name or an object.'
        role = (entry.get('role') or '').strip().lower()
        if role not in PERSON_ROLES:
            return None, ('Unknown role "%s". Allowed: %s.'
                          % (role, ', '.join(PERSON_ROLES)))
        if role in seen:
            return None, f'Role "{role}" was given twice.'
        seen.add(role)
        rate_minor = entry.get('rate_minor')
        if rate_minor is None and entry.get('rate') is not None:
            try:
                rate_minor = int(round(float(entry['rate']) * 100))
            except (TypeError, ValueError):
                return None, 'Role rate must be a number.'
        out.append({
            'role': role,
            'trade': (str(entry.get('trade') or '').strip() or None),
            'rate_minor': rate_minor,
        })
    return out, None


def _validate_person_fields(payload, partial=False):
    """-> (clean_dict, error_message)."""
    clean = {}
    if not partial or 'name' in payload:
        name = (payload.get('name') or '').strip()
        if not name:
            return None, 'Person name is required.'
        if len(name) > 120:
            return None, 'Person name is too long (max 120).'
        clean['name'] = name
    if 'phone' in payload or not partial:
        phone = (payload.get('phone') or '').strip()
        if len(phone) > 30:
            return None, 'Phone is too long (max 30).'
        clean['phone'] = phone or None
    if 'notes' in payload:
        notes = (payload.get('notes') or '').strip()
        if len(notes) > 300:
            return None, 'Notes are too long (max 300).'
        clean['notes'] = notes or None
    return clean, None


def _set_roles(person, role_dicts):
    person.roles = [
        PersonRole(role=r['role'], trade=r['trade'],
                   rate_minor=r['rate_minor'], is_active=True)
        for r in role_dicts]


def _audit(action, detail, entity_type, entity_id):
    log_action(current_user, action,
               f'{current_user.username.title()} {detail}',
               entity_type, entity_id)


def register(app):

    # ------------------------------------------------------------------
    # Persons
    # ------------------------------------------------------------------
    @app.route('/api/v1/persons')
    @_require_read
    def api_v1_persons():
        query = Person.query
        if request.args.get('include_void') not in ('1', 'true'):
            query = query.filter(Person.is_void == False)  # noqa: E712
        role = (request.args.get('role') or '').strip().lower()
        if role:
            if role not in PERSON_ROLES:
                return err('validation',
                           f'Unknown role "{role}". Allowed: '
                           f'{", ".join(PERSON_ROLES)}.', 400)
            query = (query.join(PersonRole)
                     .filter(PersonRole.role == role,
                             PersonRole.is_active == True))  # noqa: E712
            query = query.distinct()
        query = apply_search(query, [Person.name, Person.phone],
                             request.args.get('q'))
        query = query.order_by(Person.name.asc())
        page, per_page = parse_pagination(request.args, default_per_page=25,
                                          max_per_page=100)
        items, meta = paginate_query(query, page=page, per_page=per_page)
        return ok([_person_dict(p) for p in items], meta=meta)

    @app.route('/api/v1/persons', methods=['POST'])
    @_require_write
    def api_v1_create_person():
        payload = request.get_json(silent=True) or {}
        clean, error = _validate_person_fields(payload)
        if error:
            return err('validation', error, 400)
        roles, error = _parse_roles(payload.get('roles'))
        if error:
            return err('validation', error, 400)
        person = Person(**clean)
        db.session.add(person)
        db.session.flush()
        _set_roles(person, roles)
        _audit('create', f'created person #{person.id} ({person.name}) '
                         f'roles={[r["role"] for r in roles]}',
               'person', person.id)
        db.session.commit()
        return ok(_person_dict(person), status=201)

    @app.route('/api/v1/persons/<int:person_id>')
    @_require_read
    def api_v1_person_detail(person_id):
        person = Person.query.get(person_id)
        if person is None:
            return err('not_found', 'Person not found.', 404)
        return ok(_person_dict(person))

    @app.route('/api/v1/persons/<int:person_id>', methods=['PATCH'])
    @_require_write
    def api_v1_update_person(person_id):
        person = Person.query.get(person_id)
        if person is None:
            return err('not_found', 'Person not found.', 404)
        payload = request.get_json(silent=True) or {}
        clean, error = _validate_person_fields(payload, partial=True)
        if error:
            return err('validation', error, 400)
        roles = None
        if 'roles' in payload:
            roles, error = _parse_roles(payload.get('roles'))
            if error:
                return err('validation', error, 400)
        for key, value in clean.items():
            setattr(person, key, value)
        if roles is not None:
            _set_roles(person, roles)
        _audit('update', f'updated person #{person.id} ({person.name})',
               'person', person.id)
        db.session.commit()
        return ok(_person_dict(person))

    @app.route('/api/v1/persons/<int:person_id>/void', methods=['POST'])
    @_require_write
    def api_v1_void_person(person_id):
        person = Person.query.get(person_id)
        if person is None:
            return err('not_found', 'Person not found.', 404)
        if person.is_void:
            return err('conflict', 'Person is already voided.', 409)
        person.is_void = True
        _audit('void', f'voided person #{person.id} ({person.name})',
               'person', person.id)
        db.session.commit()
        return ok(_person_dict(person))

    @app.route('/api/v1/persons/<int:person_id>/restore', methods=['POST'])
    @_require_write
    def api_v1_restore_person(person_id):
        person = Person.query.get(person_id)
        if person is None:
            return err('not_found', 'Person not found.', 404)
        if not person.is_void:
            return err('conflict', 'Person is not voided.', 409)
        person.is_void = False
        _audit('restore', f'restored person #{person.id} ({person.name})',
               'person', person.id)
        db.session.commit()
        return ok(_person_dict(person))

    # ------------------------------------------------------------------
    # Projects + wizard
    # ------------------------------------------------------------------
    def _generate_project_code(name):
        slug = re.sub(r'[^A-Z0-9]', '', (name or '').upper())[:12] or 'PRJ'
        candidate, n = slug, 2
        while Project.query.filter_by(project_code=candidate).first():
            suffix = f'-{n}'
            candidate = slug[:20 - len(suffix)] + suffix
            n += 1
        return candidate

    def _project_detail_dict(project):
        stages = (Stage.query.filter_by(project_id=project.id)
                  .order_by(Stage.id.asc()).all())
        team_rows = (ProjectTeamMember.query
                     .filter_by(project_id=project.id)
                     .order_by(ProjectTeamMember.id.asc()).all())
        team = []
        for row in team_rows:
            person = row.person
            team.append({
                'person_id': row.person_id,
                'name': person.name if person else None,
                'role_on_project': row.role_on_project,
                'roles': [r.role for r in person.roles] if person else [],
            })
        return {
            'id': project.id,
            'name': project.name,
            'code': project.project_code,
            'status': project.status,
            'client': project.client,
            'stages': [{'id': s.id, 'name': s.name, 'status': s.status}
                       for s in stages],
            'team': team,
        }

    @app.route('/api/v1/projects')
    @_require_read
    def api_v1_projects():
        query = apply_search(Project.query, [Project.name, Project.project_code],
                             request.args.get('q'))
        query = query.order_by(Project.name.asc())
        page, per_page = parse_pagination(request.args, default_per_page=25,
                                          max_per_page=100)
        items, meta = paginate_query(query, page=page, per_page=per_page)
        stage_counts = dict(
            db.session.query(Stage.project_id, func.count(Stage.id))
            .group_by(Stage.project_id).all())
        team_counts = dict(
            db.session.query(ProjectTeamMember.project_id,
                             func.count(ProjectTeamMember.id))
            .group_by(ProjectTeamMember.project_id).all())
        return ok([{
            'id': p.id, 'name': p.name, 'code': p.project_code,
            'status': p.status,
            'stages_count': int(stage_counts.get(p.id, 0)),
            'team_count': int(team_counts.get(p.id, 0)),
        } for p in items], meta=meta)

    @app.route('/api/v1/projects', methods=['POST'])
    @_require_write
    def api_v1_create_project():
        """Wizard: project + stages + team in one transaction."""
        payload = request.get_json(silent=True) or {}
        name = (payload.get('name') or '').strip()
        if not name:
            return err('validation', 'Project name is required.', 400)
        if len(name) > 100:
            return err('validation', 'Project name is too long (max 100).', 400)

        code = (payload.get('code') or '').strip().upper()
        if code:
            if len(code) > 20:
                return err('validation', 'Project code is too long (max 20).', 400)
            if Project.query.filter_by(project_code=code).first():
                return err('conflict',
                           f'A project with code "{code}" already exists.', 409)
        else:
            code = _generate_project_code(name)

        stage_names = []
        raw_stages = payload.get('stages') or []
        if not isinstance(raw_stages, list):
            return err('validation', 'stages must be a list.', 400)
        for entry in raw_stages:
            sname = (entry if isinstance(entry, str)
                     else (entry or {}).get('name') or '').strip() \
                if isinstance(entry, (str, dict)) else ''
            if not sname:
                return err('validation', 'Every stage needs a name.', 400)
            stage_names.append(sname)

        team_entries, seen_persons = [], set()
        raw_team = payload.get('team') or []
        if not isinstance(raw_team, list):
            return err('validation', 'team must be a list.', 400)
        for entry in raw_team:
            if not isinstance(entry, dict):
                return err('validation',
                           'Each team entry must be an object with person_id.', 400)
            try:
                pid = int(entry.get('person_id'))
            except (TypeError, ValueError):
                return err('validation', 'Team entries need a numeric person_id.', 400)
            if pid in seen_persons:
                continue
            seen_persons.add(pid)
            if Person.query.get(pid) is None:
                return err('validation',
                           f'Team member person #{pid} not found.', 400)
            team_entries.append({
                'person_id': pid,
                'role_on_project': (str(entry.get('role_on_project') or '')
                                    .strip() or None),
            })

        project = Project(name=name, project_code=code,
                          client=(payload.get('client') or '').strip() or None,
                          status='Active')
        db.session.add(project)
        db.session.flush()
        for sname in stage_names:
            db.session.add(Stage(project_id=project.id, name=sname,
                                 status='Active'))
        for member in team_entries:
            db.session.add(ProjectTeamMember(project_id=project.id, **member))
        _audit('create', f'created project #{project.id} ({name}) '
                         f'stages={len(stage_names)} team={len(team_entries)}',
               'project', project.id)
        db.session.commit()
        return ok(_project_detail_dict(project), status=201)

    @app.route('/api/v1/projects/<int:project_id>')
    @_require_read
    def api_v1_project_detail(project_id):
        project = Project.query.get(project_id)
        if project is None:
            return err('not_found', 'Project not found.', 404)
        return ok(_project_detail_dict(project))

    @app.route('/api/v1/projects/<int:project_id>/stages', methods=['POST'])
    @_require_write
    def api_v1_add_stage(project_id):
        project = Project.query.get(project_id)
        if project is None:
            return err('not_found', 'Project not found.', 404)
        payload = request.get_json(silent=True) or {}
        name = (payload.get('name') or '').strip()
        if not name:
            return err('validation', 'Stage name is required.', 400)
        stage = Stage(project_id=project.id, name=name, status='Active')
        db.session.add(stage)
        db.session.flush()
        _audit('create', f'added stage #{stage.id} ({name}) to project '
                         f'#{project.id}', 'stage', stage.id)
        db.session.commit()
        return ok({'id': stage.id, 'name': stage.name,
                   'status': stage.status, 'project_id': project.id},
                  status=201)

    @app.route('/api/v1/projects/<int:project_id>/team', methods=['POST'])
    @_require_write
    def api_v1_assign_team(project_id):
        project = Project.query.get(project_id)
        if project is None:
            return err('not_found', 'Project not found.', 404)
        payload = request.get_json(silent=True) or {}
        try:
            person_id = int(payload.get('person_id'))
        except (TypeError, ValueError):
            return err('validation', 'person_id is required.', 400)
        person = Person.query.get(person_id)
        if person is None:
            return err('validation', f'Person #{person_id} not found.', 400)
        existing = (ProjectTeamMember.query
                    .filter_by(project_id=project_id, person_id=person_id)
                    .first())
        if existing is not None:
            return err('conflict',
                       f'{person.name} is already on this project team.', 409)
        row = ProjectTeamMember(
            project_id=project_id, person_id=person_id,
            role_on_project=(str(payload.get('role_on_project') or '')
                             .strip() or None))
        db.session.add(row)
        db.session.flush()
        _audit('create', f'assigned person #{person_id} ({person.name}) '
                         f'to project #{project_id} team',
               'project_team', row.id)
        db.session.commit()
        return ok({'project_id': project_id, 'person_id': person_id,
                   'name': person.name,
                   'role_on_project': row.role_on_project}, status=201)

    # ------------------------------------------------------------------
    # Materials (category as a tag)
    # ------------------------------------------------------------------
    def _material_dict(mat):
        return {
            'id': mat.id,
            'name': mat.name,
            'unit': mat.unit,
            'category': ({'id': mat.category.id, 'name': mat.category.name}
                         if mat.category else None),
        }

    @app.route('/api/v1/materials/categories')
    @_require_read
    def api_v1_material_categories():
        cats = (MaterialCategory.query
                .filter(MaterialCategory.is_void == False)  # noqa: E712
                .order_by(MaterialCategory.name.asc()).all())
        return ok([{'id': c.id, 'name': c.name} for c in cats])

    @app.route('/api/v1/materials')
    @_require_read
    def api_v1_materials():
        query = MaterialV2.query
        if request.args.get('include_void') not in ('1', 'true'):
            query = query.filter(MaterialV2.is_void == False)  # noqa: E712
        category = (request.args.get('category') or '').strip()
        category_id = request.args.get('category_id', type=int)
        if category_id:
            query = query.filter(MaterialV2.category_id == category_id)
        elif category:
            query = (query.join(MaterialCategory)
                     .filter(func.lower(MaterialCategory.name)
                             == category.lower()))
        query = apply_search(query, [MaterialV2.name], request.args.get('q'))
        query = query.order_by(MaterialV2.name.asc())
        page, per_page = parse_pagination(request.args, default_per_page=25,
                                          max_per_page=100)
        items, meta = paginate_query(query, page=page, per_page=per_page)
        return ok([_material_dict(m) for m in items], meta=meta)

    @app.route('/api/v1/materials', methods=['POST'])
    @_require_write
    def api_v1_create_material():
        payload = request.get_json(silent=True) or {}
        name = (payload.get('name') or '').strip()
        if not name:
            return err('validation', 'Material name is required.', 400)
        unit = (payload.get('unit') or 'KG').strip().upper() or 'KG'
        if len(unit) > 20:
            return err('validation', 'Unit is too long (max 20).', 400)
        duplicate = (MaterialV2.query
                     .filter(MaterialV2.is_void == False,  # noqa: E712
                             func.lower(MaterialV2.name) == name.lower())
                     .first())
        if duplicate is not None:
            return err('conflict',
                       f'A material named "{name}" already exists.', 409)

        category = None
        category_id = payload.get('category_id')
        try:
            category_id = int(category_id) if category_id is not None else None
        except (TypeError, ValueError):
            return err('validation', 'category_id must be a number.', 400)
        category_name = (payload.get('category_name') or '').strip()
        if category_id:
            category = MaterialCategory.query.get(category_id)
            if category is None or category.is_void:
                return err('validation',
                           f'Category #{category_id} not found.', 400)
        elif category_name:
            category = (MaterialCategory.query
                        .filter(MaterialCategory.is_void == False,  # noqa: E712
                                func.lower(MaterialCategory.name)
                                == category_name.lower())
                        .first())
            if category is None:
                category = MaterialCategory(name=category_name)
                db.session.add(category)
                db.session.flush()

        mat = MaterialV2(name=name, unit=unit,
                         category_id=category.id if category else None)
        db.session.add(mat)
        db.session.flush()
        _audit('create', f'created material #{mat.id} ({name}) unit={unit}'
                         + (f' category={category.name}' if category else ''),
               'material_v2', mat.id)
        db.session.commit()
        return ok(_material_dict(mat), status=201)

    # ------------------------------------------------------------------
    # Supplier lifecycle (detail/edit/void/restore)
    # ------------------------------------------------------------------
    @app.route('/api/v1/suppliers/<int:supplier_id>')
    @_require_read
    def api_v1_supplier_detail(supplier_id):
        supplier = Supplier.query.get(supplier_id)
        if supplier is None:
            return err('not_found', 'Supplier not found.', 404)
        return ok(_supplier_dict(supplier))

    @app.route('/api/v1/suppliers/<int:supplier_id>', methods=['PATCH'])
    @_require_write
    def api_v1_update_supplier(supplier_id):
        supplier = Supplier.query.get(supplier_id)
        if supplier is None:
            return err('not_found', 'Supplier not found.', 404)
        payload = request.get_json(silent=True) or {}
        if 'name' in payload:
            name = (payload.get('name') or '').strip()
            if not name:
                return err('validation', 'Supplier name is required.', 400)
            duplicate = (Supplier.query
                         .filter(Supplier.is_void == False,  # noqa: E712
                                 Supplier.id != supplier.id,
                                 func.lower(Supplier.name) == name.lower())
                         .first())
            if duplicate is not None:
                return err('conflict',
                           f'A supplier named "{name}" already exists.', 409)
            supplier.name = name
        for field in ('phone', 'email', 'address'):
            if field in payload:
                setattr(supplier, field,
                        (str(payload.get(field) or '').strip() or None))
        _audit('update', f'updated supplier #{supplier.id} ({supplier.name})',
               'supplier', supplier.id)
        db.session.commit()
        return ok(_supplier_dict(supplier))

    @app.route('/api/v1/suppliers/<int:supplier_id>/void', methods=['POST'])
    @_require_write
    def api_v1_void_supplier(supplier_id):
        supplier = Supplier.query.get(supplier_id)
        if supplier is None:
            return err('not_found', 'Supplier not found.', 404)
        if supplier.is_void:
            return err('conflict', 'Supplier is already voided.', 409)
        supplier.is_void = True
        _audit('void', f'voided supplier #{supplier.id} ({supplier.name})',
               'supplier', supplier.id)
        db.session.commit()
        return ok(_supplier_dict(supplier))

    @app.route('/api/v1/suppliers/<int:supplier_id>/restore', methods=['POST'])
    @_require_write
    def api_v1_restore_supplier(supplier_id):
        supplier = Supplier.query.get(supplier_id)
        if supplier is None:
            return err('not_found', 'Supplier not found.', 404)
        if not supplier.is_void:
            return err('conflict', 'Supplier is not voided.', 409)
        supplier.is_void = False
        _audit('restore', f'restored supplier #{supplier.id} ({supplier.name})',
               'supplier', supplier.id)
        db.session.commit()
        return ok(_supplier_dict(supplier))
