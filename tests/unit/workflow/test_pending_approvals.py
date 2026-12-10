from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
import asyncio
from app.core.exceptions import WorkflowError
from app.models.company import Company
from app.services.workflow.admin import AdminService
from app.services.workflow.access import Actor

def test_counts_only_pending_live_companies():
    repo = SimpleNamespace(count=AsyncMock(return_value=1234))
    result = asyncio.run(AdminService(repo).pending_approvals(Actor('admin', 'ADMIN', None)))
    assert result == {'pending_companies': 1234}
    repo.count.assert_awaited_once_with(Company, {'deleted_at': None, 'registration_status': 'PENDING'})

def test_recruiter_cannot_read_global_approval_count():
    repo = SimpleNamespace(count=AsyncMock())
    with pytest.raises(WorkflowError) as caught:
        asyncio.run(AdminService(repo).pending_approvals(Actor('recruiter', 'RECRUITER', 'company')))
    assert caught.value.status_code == 403
    repo.count.assert_not_called()
