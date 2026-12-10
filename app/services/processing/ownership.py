"""Kernel-backed single writer ownership, held for the entire Docker process.

Never take a Mongo writer lock over just because a wall-clock lease elapsed.
All deployments sharing a database must also share the same upload filesystem.
"""
from hashlib import sha256
from pathlib import Path
from uuid import uuid4


class RuntimeOwnership:
    def __init__(self, upload_dir, database_name):
        self.path = Path(upload_dir) / ('.writer-' + sha256(database_name.encode()).hexdigest()[:20])
        self.file = None
        self.boot = uuid4().hex

    def acquire(self):
        import sys
        if sys.platform == 'win32':
            raise RuntimeError('Backend runtime requires Linux kernel file locks. On Windows, run docker compose up --build. Offline tools and unit tests remain supported.')
        import fcntl
        import os
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = self.path.open('a+')
        try:
            fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            self.file = None
            raise RuntimeError('Another backend writer owns this database/upload filesystem.') from None
        self.file.seek(0)
        self.storage_id = self.file.read().strip()
        if not self.storage_id:
            self.storage_id = uuid4().hex
            self.file.write(self.storage_id)
            self.file.flush()
            os.fsync(self.file.fileno())
        self.prefix = 'runtime:' + self.storage_id + ':'
        self.token_prefix = self.prefix + self.boot + ':'

    async def register(self, database):
        from pymongo.errors import DuplicateKeyError
        try:
            result = await database.runtime_owners.update_one(
                {'_id': 'writer', 'storage_id': self.storage_id},
                {'$set': {'boot': self.boot}, '$setOnInsert': {'storage_id': self.storage_id}}, upsert=True)
        except DuplicateKeyError:
            raise RuntimeError('This database belongs to a different upload filesystem; recovery is refused.') from None
        if not result.acknowledged:
            raise RuntimeError('Runtime ownership was not acknowledged.')

    def close(self):
        if self.file is not None:
            self.file.close()
            self.file = None
