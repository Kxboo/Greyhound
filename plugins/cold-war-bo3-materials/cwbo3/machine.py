"""This PC, measured once at the start of an export: only what the export's own settings need, nothing else is read.

    the export disk's speed      a two-second test inside the export's own work folder: small files written and removed again
    cores and free memory        how many pictures can be converted at once without starving the game and the PC
    free space on the export disk  so an export that cannot fit stops at the start with a clear message, not halfway

No security settings, cloud folders or hardware lists are read (the user asked for only what is needed, 2026-11-27).

choose() turns that into the export's settings: how many models Greyhound writes at once, how many pictures are converted at once.
A slow disk gets few writers (more only queue up: 11 requests were waiting on a USB hard disk with 8), a fast disk many; the CPU work
(pictures) follows the cores and the free memory.
"""
import ctypes
import os
import shutil
import tempfile
import time
from ctypes import wintypes
from pathlib import Path


def small_file_rate(folder, files=200, size=4096, budget=2.0):
    """small files written, flushed to the disk and removed per second in folder (what thousands of model and picture files need)"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    probe = Path(tempfile.mkdtemp(prefix='_disk_probe_', dir=str(folder)))
    data = os.urandom(size)
    t0, n = time.perf_counter(), 0
    try:
        for i in range(files):
            with open(probe / ('f%04d.bin' % i), 'wb') as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            n += 1
            if time.perf_counter() - t0 > budget:
                break
        return n / max(time.perf_counter() - t0, 1e-6)
    except OSError:
        return None
    finally:
        shutil.rmtree(probe, ignore_errors=True)


def free_memory_gb():
    class MS(ctypes.Structure):
        _fields_ = [('dwLength', wintypes.DWORD), ('dwMemoryLoad', wintypes.DWORD), ('ullTotalPhys', ctypes.c_uint64), ('ullAvailPhys', ctypes.c_uint64),
                    ('ullTotalPageFile', ctypes.c_uint64), ('ullAvailPageFile', ctypes.c_uint64), ('ullTotalVirtual', ctypes.c_uint64),
                    ('ullAvailVirtual', ctypes.c_uint64), ('ullAvailExtendedVirtual', ctypes.c_uint64)]
    m = MS()
    m.dwLength = ctypes.sizeof(MS)
    try:
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.ullAvailPhys / 2 ** 30
    except (AttributeError, OSError):
        return None


def profile(export_folder, work_folder=None):
    """the disk speed of the work folder, cores, free memory, free space on the export disk"""
    rate = small_file_rate(work_folder or export_folder)
    free = free_memory_gb()
    try:
        space = shutil.disk_usage(str(Path(export_folder).anchor or export_folder)).free / 2 ** 30
    except OSError:
        space = None
    return dict(small_files_per_s=round(rate) if rate else None, cores=os.cpu_count() or 4,
                free_memory_gb=round(free, 1) if free else None, free_space_gb=round(space, 1) if space is not None else None)


def choose(p):
    """the export's settings from a profile: model writers at once, picture converters at once"""
    rate = p.get('small_files_per_s') or 0
    # Calibrated 2026-11-27: the test flushes every file to the disk (harsh), so an NVMe SSD measures ~750 a second; 8 writers there exported
    # mp_sm_amsterdam's 2,076 models in 2 min 46 s. A USB hard disk measures far lower, and 8 writers left 11 requests queued on it.
    writers = 8 if rate >= 300 else 5 if rate >= 100 else 3          # a slow disk only queues more writers up
    cores = p.get('cores') or 4
    free = p.get('free_memory_gb')
    by_mem = max(1, int(free // 0.25)) if free else cores          # a picture converter used ~0.2 GB (12 of them ran beside the game all day)
    pictures = max(1, min(cores - 2, by_mem, 12))
    speed = 'fast' if rate >= 300 else 'medium' if rate >= 100 else 'slow'
    return dict(model_writers=writers, picture_workers=pictures, disk='%s disk (%s small files a second)' % (speed, p.get('small_files_per_s') or '?'))


def summary(p, c):
    """one line about what was measured and chosen, and the warnings that matter"""
    line = ('This PC: %d cores, %s GB memory free, %s GB disk free  ->  %d models written at once, %d converted at once, pictures on %d threads' % (
                p['cores'], p.get('free_memory_gb') or '?', p.get('free_space_gb') or '?', c['model_writers'], c['picture_workers'], min(8, p['cores'])))
    warn = []
    if p.get('free_space_gb') is not None and p['free_space_gb'] < 15:
        warn.append('!! only %.1f GB free on the export disk: a large map needs about 10-20 GB while it is made.' % p['free_space_gb'])
    if p.get('free_memory_gb') is not None and p['free_memory_gb'] < 3:
        warn.append('!! only %.1f GB of memory free: the export converts fewer models at once; closing other programs makes it faster.' % p['free_memory_gb'])
    return line, warn
