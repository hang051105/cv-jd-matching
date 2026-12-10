"""Interactive, insert-only administrator bootstrap. Never resets an account."""
import getpass
import sys
import warnings
from datetime import datetime, timezone
from hashlib import sha256

from bson import ObjectId
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

from app.core.config import Settings
from app.core.security import hash_password


class AdminConflict(ValueError):
    pass


def existing_admin(collection, email):
    row = collection.find_one({'email': email}, {'role': 1, 'account_status': 1, 'deleted_at': 1})
    if row is None:
        return False
    if row.get('role') != 'ADMIN' or row.get('account_status') != 'APPROVED' or row.get('deleted_at') is not None:
        raise AdminConflict('Email đã tồn tại nhưng không phải admin đang hoạt động. Không thay đổi tài khoản.')
    return True


def seed_admin(collection, name, email, password):
    name, email = name.strip(), email.strip()
    if not name or not email or '@' not in email or any(c.isspace() for c in email):
        raise ValueError('Tên và email không hợp lệ.')
    if existing_admin(collection, email):
        return 'NO_OP'
    if not 1 <= len(password) <= 1024:
        raise ValueError('Mật khẩu cần từ 1 đến 1024 ký tự.')
    now = datetime.now(timezone.utc)
    document = {
        '_id': ObjectId(sha256(('seed-admin:' + email).encode('utf-8')).hexdigest()[:24]),
        'name': name, 'email': email, 'password_hash': hash_password(password),
        'role': 'ADMIN', 'account_status': 'APPROVED', 'company_id': None,
        'created_at': now, 'updated_at': now, 'deleted_at': None,
    }
    try:
        collection.insert_one(document)
    except DuplicateKeyError:
        if not existing_admin(collection, email):
            raise AdminConflict('Có xung đột khi tạo tài khoản. Không ghi đè dữ liệu.')
        return 'NO_OP'
    return 'INSERTED'


def main():
    try:
        if not sys.stdin.isatty():
            print('Cần terminal tương tác. Dùng docker compose exec, không dùng -T hoặc truyền mật khẩu qua lệnh.')
            return 1
        settings = Settings()
        email = input('Email đăng nhập admin: ').strip()
        if not email or '@' not in email or any(c.isspace() for c in email):
            raise ValueError('Email không hợp lệ.')
        with MongoClient(settings.mongo_uri.get_secret_value(), serverSelectionTimeoutMS=5000) as client:
            users = client[settings.mongo_db_name]['users']
            if existing_admin(users, email):
                print('Admin đã tồn tại và đang hoạt động. Không đổi mật khẩu.')
                return 0
            name = input('Tên hiển thị: ').strip()
            # Fail instead of falling back to visible password entry.
            with warnings.catch_warnings():
                warnings.simplefilter('error', getpass.GetPassWarning)
                password = getpass.getpass('Mật khẩu (không hiển thị): ')
                confirm = getpass.getpass('Nhập lại mật khẩu: ')
            if password != confirm:
                raise ValueError('Hai mật khẩu không khớp. Chưa tạo tài khoản.')
            result = seed_admin(users, name, email, password)
        print('Đã tạo admin, có thể đăng nhập.' if result == 'INSERTED' else
              'Admin đã tồn tại. Không đổi mật khẩu.')
        return 0
    except (AdminConflict, ValueError) as exc:
        # Settings errors may contain sensitive input: do not print them.
        from pydantic import ValidationError
        print('Cấu hình Mongo không hợp lệ.' if isinstance(exc, ValidationError) else str(exc))
    except (OSError, PyMongoError, getpass.GetPassWarning):
        print('Không thể tạo admin. Kiểm tra kết nối Mongo và terminal. Không ghi đè tài khoản.')
    except (EOFError, KeyboardInterrupt):
        print('\nĐã hủy.')
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
