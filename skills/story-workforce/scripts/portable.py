"""Local filesystem helpers, Python 3.9+."""
import os
import re
import shutil
import sys
from contextlib import contextmanager
from pathlib import Path


def utf8_console():
    # On Windows a redirected pipe can otherwise use the local ANSI code page.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')


def portable_name(value):
    if re.fullmatch(r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])', value, re.I):
        raise ValueError('reserved Windows device name: ' + value)
    return value


def relative_name(value):
    """Use one spelling for new receipts and older Windows receipts."""
    value = str(value).replace('\\', '/')
    if not value or value.startswith('/') or ':' in value or '..' in value.split('/'):
        raise ValueError('expected a relative project path: ' + value)
    return Path(value).as_posix()


@contextmanager
def writer_lock(project):
    """Serialize revision checks and publication, also when links are disabled."""
    if os.name == 'nt':
        import msvcrt
        with (project / '.writer.lock').open('a+b') as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fd = os.open(project, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def publish_receipt(source, target):
    """The caller holds writer_lock. Temp and target are on the same volume."""
    if os.path.lexists(target):
        raise FileExistsError(str(target))
    source.replace(target)


def restore_missing(source, target):
    """Restore without replacing an existing file, including on non-link filesystems."""
    try:
        os.link(source, target)
        return
    except FileExistsError:
        raise
    except OSError:
        pass
    with target.open('xb') as output:
        try:
            with source.open('rb') as data:
                shutil.copyfileobj(data, output)
            output.close()
            shutil.copystat(source, target)
        except BaseException:
            output.close()
            target.unlink()
            raise
