"""All Records page and its CSV download (admin only, read-only)."""
import csv
import io
from datetime import datetime

from flask import Response, abort, render_template, request
from flask_login import current_user, login_required

from hdc.models.projects import Project, Stage
from hdc.services import all_records
from hdc.services.company_position import position

PER_PAGE = 50


def _date(name):
    try:
        return datetime.strptime(request.args.get(name, ''), '%Y-%m-%d').date()
    except ValueError:
        return None


def _safe_cell(value):
    """Stop spreadsheet programs from running typed text as a formula."""
    value = str(value or '')
    return "'" + value if value[:1] in ('=', '+', '-', '@') else value


def _admin_only_page():
    if (current_user.role or '').strip().lower() != 'admin':
        abort(403)


def _read():
    _admin_only_page()
    view = request.args.get('view', 'money')
    if view not in all_records.LOADERS:
        view = 'money'
    filters = {
        'date_from': _date('from'), 'date_to': _date('to'),
        'project': request.args.get('project', ''),
        'stage_id': request.args.get('stage', type=int),
        'kind': request.args.get('kind', ''), 'who': request.args.get('who', ''),
        'text': request.args.get('q', '').strip(),
    }
    rows, kinds, names = all_records.collect(view, **filters)
    return view, filters, rows, kinds, names


def register(app):
    @app.route('/hdc/company')
    @login_required
    def hdc_company_position():
        _admin_only_page()
        return render_template('records/company_position.html', **position())

    @app.route('/hdc/records')
    @login_required
    def hdc_all_records():
        view, filters, rows, kinds, names = _read()
        pages = max(1, (len(rows) + PER_PAGE - 1) // PER_PAGE)
        page = min(max(1, request.args.get('page', 1, type=int)), pages)
        shown = rows[(page - 1) * PER_PAGE: page * PER_PAGE]
        all_records.add_entered_by(shown)
        args = {k: v for k, v in request.args.items() if k != 'page' and v}
        return render_template(
            'records/all_records.html', view=view, views=all_records.VIEWS,
            f=filters, rows=shown, count=len(rows), page=page, pages=pages,
            totals=all_records.totals(view, rows), kinds=kinds, names=names, args=args,
            projects=Project.query.order_by(Project.name).all(),
            stages=Stage.query.order_by(Stage.project_id, Stage.id).all())

    @app.route('/hdc/records.csv')
    @login_required
    def hdc_all_records_csv():
        view, _filters, rows, _kinds, _names = _read()
        all_records.add_entered_by(rows)
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(['Date', 'Type', 'Project', 'Stage', 'From/To or Name', 'Details',
                         'Qty', 'Unit', 'Amount', 'Direction', 'Entered by', 'Ref'])
        for r in rows:
            writer.writerow([r['date'], r['kind']] + [_safe_cell(r[k]) for k in
                            ('project', 'stage', 'who', 'details')] +
                            ['' if r['qty'] is None else r['qty'], _safe_cell(r['unit']),
                             f"{r['amount']:.2f}", r['flow'], _safe_cell(r['by']), r['ref']])
        return Response('\ufeff' + out.getvalue(), mimetype='text/csv', headers={
            'Content-Disposition': f'attachment; filename=hdc-{view}-records.csv'})
