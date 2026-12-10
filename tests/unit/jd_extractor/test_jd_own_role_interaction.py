"""An own-role marker is not a collaboration recipient."""
import pytest
from app.services.interaction_frames import interaction_frames

@pytest.mark.parametrize('text',[
 'Có ít nhất 3 năm kinh nghiệm làm việc với vai trò Backend Developer',
 'Có kinh nghiệm làm việc với vị trí Java Developer',
 'Experience working with the role of Backend Developer',
])
def test_own_role_is_not_an_interaction(text):
 assert interaction_frames(text)==[]

@pytest.mark.parametrize('text',[
 'Có khả năng làm việc với Backend Developer',
 'Experience working with Backend Developers',
 'Collaborate with designers and engineers',
])
def test_real_collaboration_is_preserved(text):
 assert interaction_frames(text)
