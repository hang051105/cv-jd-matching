"""Atomic rolling request budgets with expiring, hashed identities.

IP budgets cover many accounts sharing an IP. Login also has an account/IP
budget; there is deliberately no account-global hard lock that another IP can
use to deny a legitimate login. Distributed attacks across many IPs against one
account also share a failure-only budget. Correct credentials bypass that
failure budget, so it cannot become an account-global lockout. Verification
concurrency is bounded separately by AuthService. Credentials stay generic.
Only explicitly trusted peer networks may supply a single X-Real-IP value; XFF
is ignored. Deployments must have that proxy replace client-supplied X-Real-IP.
"""
import hmac
import ipaddress
import math
from hashlib import sha256

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError


class RequestLimits:
    def __init__(self, database, settings):
        self.db, self.settings = database, settings
        self.secret = settings.jwt_secret.get_secret_value().encode()
        self.networks = [ipaddress.ip_network(value.strip()) for value in settings.trusted_proxy_networks.split(',') if value.strip()]

    async def initialize(self):
        await self.db.request_budgets.create_index('expires_at', expireAfterSeconds=0)

    async def check(self, request):
        path = request.url.path
        if request.method != 'POST':
            return None
        if path == '/auth/login':
            group, limit, window = 'login', self.settings.auth_rate_limit, 60
        elif path in ('/auth/register', '/public/company-registrations'):
            group, limit, window = 'register', self.settings.registration_rate_limit, 300
        elif path.startswith('/public/jobs/') and path.endswith('/apply'):
            group, limit, window = 'apply', self.settings.public_apply_rate_limit, 3600
            pending = await self.db.processing_tasks.count_documents({'state': {'$in': ['PENDING', 'RUNNING']}},
                limit=self.settings.max_pending_tasks)
            if pending >= self.settings.max_pending_tasks:
                return 503, 'PROCESSING_CAPACITY', 'Hệ thống đang xử lý nhiều hồ sơ. Vui lòng thử lại sau.', 30
        elif path == '/public/submissions/status':
            group, limit, window = 'tracking', self.settings.tracking_rate_limit, 60
        else:
            return None
        return await self._budget(group, self.client_ip(request), limit, window)

    def client_ip(self, request):
        client = request.client.host if request.client else 'unknown'
        try:
            peer = ipaddress.ip_address(client)
            client = str(peer)
            if any(peer in network for network in self.networks):
                forwarded = request.headers.get('x-real-ip')
                if forwarded:
                    client = str(ipaddress.ip_address(forwarded))
        except ValueError:
            # Malformed forwarding never changes the authenticated peer identity.
            pass
        return client

    async def check_account(self, request, email):
        """Called after LoginRequest validation; never reads/consumes HTTP body."""
        identity = self.client_ip(request) + ':' + str(email).strip().casefold()
        return await self._budget('login-account-ip', identity, self.settings.auth_rate_limit, 60)

    async def record_login_failure(self,email):
        # Same aggregate key across IPs, unknown/known accounts alike. Never
        # store password guesses and never gate successful authentication here.
        return await self._budget('login-failures-account',str(email).strip().casefold(),self.settings.auth_rate_limit,60)

    async def _budget(self, group, identity, limit, window):
        # A stable versioned key prevents wall-clock bucket rollover bursts.
        # Mongo $$NOW and one pipeline update make pruning/admission atomic
        # across all backend workers. Store only accepted hits, bounded by limit.
        key = hmac.new(self.secret, f'rolling-v1:{group}:{identity}'.encode(), sha256).hexdigest()
        milliseconds = window * 1000
        pipeline = [
            {'$set': {'_recent': {'$filter': {'input': {'$ifNull': ['$hits', []]}, 'as': 'hit',
                'cond': {'$gt': ['$$hit', {'$subtract': ['$$NOW', milliseconds]}]}}}}},
            {'$set': {'allowed': {'$lt': [{'$size': '$_recent'}, limit]}}},
            {'$set': {
                'hits': {'$cond': ['$allowed', {'$concatArrays': ['$_recent', ['$$NOW']]}, '$_recent']},
                'retry_after_ms': {'$cond': ['$allowed', 0,
                    {'$max': [1, {'$subtract': [{'$add': [{'$arrayElemAt': ['$_recent', 0]}, milliseconds]}, '$$NOW']}]}]},
                'expires_at': {'$add': ['$$NOW', milliseconds * 2]},
            }},
            {'$unset': '_recent'},
        ]
        try:
            row = await self.db.request_budgets.find_one_and_update({'_id': key}, pipeline,
                upsert=True, return_document=ReturnDocument.AFTER)
        except DuplicateKeyError:
            # Concurrent first insert may lose the unique _id race. Retry the
            # same atomic admission against the existing document, never bypass.
            row = await self.db.request_budgets.find_one_and_update({'_id': key}, pipeline,
                upsert=False, return_document=ReturnDocument.AFTER)
        if not row:
            raise RuntimeError('Request budget unavailable')
        if not row['allowed']:
            delay = max(1, math.ceil(row['retry_after_ms'] / 1000))
            return 429, 'RATE_LIMITED', 'Bạn đã gửi quá nhiều yêu cầu. Vui lòng thử lại sau.', delay
        return None
