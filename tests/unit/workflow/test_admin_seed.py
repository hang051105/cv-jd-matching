"""Offline seed contract; no Mongo connection."""
from copy import deepcopy

import pytest

from app.core.security import verify_password
from scripts.seed_admin import AdminConflict, seed_admin


class Users:
    def __init__(self, row=None):
        self.row = row
        self.inserts = 0

    def find_one(self, query, projection):
        return deepcopy(self.row) if self.row and self.row['email'] == query['email'] else None

    def insert_one(self, document):
        self.inserts += 1
        self.row = deepcopy(document)


def test_seed_creates_approved_admin_with_login_compatible_hash():
    users = Users()
    assert seed_admin(users, 'Admin', 'admin@example.test', 'test-password') == 'INSERTED'
    assert users.row['role'] == 'ADMIN'
    assert users.row['account_status'] == 'APPROVED'
    assert users.row['company_id'] is None
    assert verify_password('test-password', users.row['password_hash'])
    assert 'password' not in users.row


def test_seed_repeat_never_changes_password():
    users = Users()
    seed_admin(users, 'Admin', 'admin@example.test', 'first-password')
    before = deepcopy(users.row)
    assert seed_admin(users, 'New name', 'admin@example.test', 'different-password') == 'NO_OP'
    assert users.row == before
    assert users.inserts == 1


@pytest.mark.parametrize('fields', [
    {'role': 'RECRUITER'}, {'account_status': 'DISABLED'}, {'deleted_at': 'deleted'},
])
def test_seed_never_promotes_restores_or_overwrites_existing_user(fields):
    users = Users({'email': 'admin@example.test', 'role': 'ADMIN',
        'account_status': 'APPROVED', 'deleted_at': None, **fields})
    with pytest.raises(AdminConflict):
        seed_admin(users, 'Admin', 'admin@example.test', 'password')
    assert users.inserts == 0


def test_invalid_password_does_not_insert():
    users = Users()
    with pytest.raises(ValueError):
        seed_admin(users, 'Admin', 'admin@example.test', '')
    assert users.inserts == 0
