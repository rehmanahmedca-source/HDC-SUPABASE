#!/usr/bin/env python3
"""Create an HDC authorization row or reset its Supabase Auth password.

Supabase Auth owns credentials.  This command never writes a local password
hash or a reversible password copy.  Use the same Supabase environment as the
web application when running it.

Usage::

    python3 scripts/reset_admin_password.py --show
    python3 scripts/reset_admin_password.py --username admin --prompt
    python3 scripts/reset_admin_password.py --username admin --password 'YourNewPass!123'

``--prompt`` is preferred because it avoids putting the password in shell
history.  A missing Supabase identity is provisioned before the local row is
committed; an existing identity is updated through the Auth admin API.
"""

import argparse
import getpass
import os
import sys

# Allow running as `python3 scripts/reset_admin_password.py` from the repo root.
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from hdc.app import create_app                                     # noqa: E402
from hdc.config import get_runtime_settings                        # noqa: E402
from hdc.extensions import db                                      # noqa: E402
from hdc.models.auth import HDCUser                                # noqa: E402
from hdc.services import supabase_auth                             # noqa: E402
from hdc.utils.format import _is_strong_password                   # noqa: E402


def _print_db_info(settings):
    print('database     : Supabase Postgres')
    print(f'instance_dir : {settings.instance_dir} (scratch only)')


def _print_users():
    users = HDCUser.query.order_by(HDCUser.id).all()
    if not users:
        print('users        : none')
        return
    print(f'users        : {len(users)}')
    for user in users:
        identity = 'linked' if user.supabase_id else 'not linked'
        print(f'  - id={user.id} username={user.username!r} '
              f'role={user.role!r} supabase={identity}')


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--username', default=os.environ.get('HDC_BOOTSTRAP_ADMIN_USERNAME', 'admin'))
    parser.add_argument('--password', help='New password (prefer --prompt to avoid shell history).')
    parser.add_argument('--prompt', action='store_true', help='Read the new password from stdin instead.')
    parser.add_argument('--role', choices=['admin', 'manager', 'accountant', 'staff'],
                        help='Also set the user role (default: leave as-is, admin for a new user).')
    parser.add_argument('--show', action='store_true',
                        help='Only print the configured backend and existing users, then exit.')
    args = parser.parse_args()

    app = create_app()
    settings = get_runtime_settings()
    _print_db_info(settings)

    with app.app_context():
        if args.show:
            _print_users()
            return 0

        if args.prompt:
            password = getpass.getpass(f"New password for {args.username!r}: ")
            confirm = getpass.getpass('Repeat new password: ')
            if password != confirm:
                print('error        : the two passwords do not match; nothing changed.')
                return 2
        else:
            password = args.password or ''

        if not password:
            print('error        : provide --password or --prompt.')
            return 2
        ok, message = _is_strong_password(password)
        if not ok:
            print(f'error        : {message}')
            return 2

        username = args.username.strip()
        if not username:
            print('error        : username is required.')
            return 2
        user = HDCUser.query.filter_by(username=username).first()
        try:
            if user is None:
                user = HDCUser(username=username, role=args.role or 'admin')
                supabase_auth.provision_user(user, password)
                db.session.add(user)
                action = 'created with Supabase Auth identity'
            else:
                if user.supabase_id:
                    supabase_auth.reset_user_password(user, password)
                    action = 'Supabase Auth password updated'
                else:
                    supabase_auth.provision_user(user, password)
                    action = 'linked to Supabase Auth and password set'
                user.auth_version = int(user.auth_version or 0) + 1
            if args.role:
                user.role = args.role
                action += f' (role -> {args.role})'
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            print(f'error        : {exc}')
            return 1

        print(f'result       : {action} for {username!r}')
        print('next         : reload the web app, then log in with these credentials.')
        return 0


if __name__ == '__main__':
    sys.exit(main())
