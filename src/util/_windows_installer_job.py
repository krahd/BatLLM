"""Windows-only installer executor: join a kill-on-close job before spawning.

This subprocess must be invoked with the repository's isolated Python and must
never fall back to directly starting the installer if job establishment fails.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import subprocess
import sys
import time


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_longlong),
        ("job_time", ctypes.c_longlong),
        ("limit_flags", wintypes.DWORD),
        ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t),
        ("active_process_limit", wintypes.DWORD),
        ("affinity", ctypes.c_size_t),
        ("priority_class", wintypes.DWORD),
        ("scheduling_class", wintypes.DWORD),
    ]


class IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "read_operations", "write_operations", "other_operations",
        "read_bytes", "write_bytes", "other_bytes",
    )]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", BasicLimits),
        ("io", IoCounters),
        ("process_memory_limit", ctypes.c_size_t),
        ("job_memory_limit", ctypes.c_size_t),
        ("peak_process_memory_used", ctypes.c_size_t),
        ("peak_job_memory_used", ctypes.c_size_t),
    ]


class JobAccounting(ctypes.Structure):
    _fields_ = [
        ("total_user_time", ctypes.c_longlong),
        ("total_kernel_time", ctypes.c_longlong),
        ("this_period_user_time", ctypes.c_longlong),
        ("this_period_kernel_time", ctypes.c_longlong),
        ("total_page_fault_count", wintypes.DWORD),
        ("total_processes", wintypes.DWORD),
        ("active_processes", wintypes.DWORD),
        ("total_terminated_processes", wintypes.DWORD),
    ]


def run(script_name: str) -> int:
    if sys.platform != "win32":
        return 125
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]
    kernel.SetInformationJobObject.restype = wintypes.BOOL
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
        ctypes.c_void_p,
    ]
    kernel.QueryInformationJobObject.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL

    job = kernel.CreateJobObjectW(None, None)
    if not job:
        return 121
    assigned = False
    try:
        limits = ExtendedLimits()
        limits.basic.limit_flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            return 122
        # The wrapper joins before cmd.exe exists. Descendants cannot race
        # job assignment, and no breakaway privilege is enabled.
        if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
            return 123
        assigned = True
        try:
            completed = subprocess.run(
                ["cmd.exe", "/d", "/c", script_name], check=False, close_fds=True,
            )
        except OSError:
            return 125
        # The wrapper itself is the only process allowed to remain in its job.
        # If a child persists, close the job to terminate it, but mark cleanup
        # unverified so the parent retains the extracted staging directory.
        deadline = time.monotonic() + 3.0
        while True:
            accounting = JobAccounting()
            if not kernel.QueryInformationJobObject(
                job, 1, ctypes.byref(accounting), ctypes.sizeof(accounting), None
            ):
                return 124
            if accounting.active_processes == 1:
                return completed.returncode if completed.returncode != 125 else 125
            if time.monotonic() >= deadline:
                return 124
            time.sleep(0.05)
    finally:
        # Once this process joins the job, closing its last job handle here
        # would terminate this wrapper before it can report an exit code.
        # Process teardown closes the non-inheritable handle and terminates
        # any surviving descendants. Failed preflight can close it directly.
        if not assigned:
            kernel.CloseHandle(job)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(125)
    raise SystemExit(run(sys.argv[1]))
