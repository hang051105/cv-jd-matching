"""Private subprocess lifetime/resource helpers. Production runtime is Linux."""
import ctypes
import os
from pathlib import Path
import signal
import sys


def bind_parent_lifetime():
    if not sys.platform.startswith('linux'):
        return False
    expected = int(os.environ.get('CVJD_PARENT_PID', os.getppid()))
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), 'Cannot bind worker to parent lifetime')
    if os.getppid() != expected:
        os.kill(os.getpid(), signal.SIGKILL)
    return True


def child_environment():
    return {**os.environ, 'CVJD_PARENT_PID': str(os.getpid())}


def resident_bytes(pid):
    """Current RSS of this worker and descendants, not Python-only allocations."""
    if not sys.platform.startswith('linux'):
        return 0
    pending, seen, total = [pid], set(), 0
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        try:
            status = Path(f'/proc/{current}/status').read_text()
            for line in status.splitlines():
                if line.startswith('VmRSS:'):
                    total += int(line.split()[1])*1024
                    break
            threads=list(Path(f'/proc/{current}/task').iterdir())
            for thread in threads:
                try:pending.extend(int(value) for value in (thread/'children').read_text().split())
                except (OSError,ValueError):continue
        except (OSError, ValueError):
            continue  # A process may exit between the two /proc reads.
    return total
