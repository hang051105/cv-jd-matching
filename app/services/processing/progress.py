"""Process-local observation only; no timeout or claim that native work stops."""
from contextvars import ContextVar
from time import monotonic

active_progress = ContextVar('active_processing_progress', default=None)


def stage_started(stage):
    record = active_progress.get()
    if record is not None:
        record.update(stage=stage, stage_started=monotonic())
        emit=record.get('emit')
        if emit is not None:emit(stage)
