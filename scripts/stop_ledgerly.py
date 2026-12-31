"""Send Ctrl+C only to a private Windows console belonging to the launcher."""

import ctypes
import os
import sys


def interrupt(target, wrapper=None):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.FreeConsole()
    if not kernel.AttachConsole(target):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        # Attaching resets the handler table. Ignore our own Ctrl+C.
        if not kernel.SetConsoleCtrlHandler(None, True):
            raise ctypes.WinError(ctypes.get_last_error())
        ids = (ctypes.c_ulong * 8)()
        count = kernel.GetConsoleProcessList(ids, len(ids))
        members = set(ids[:count])
        if count > len(ids) or target not in members or members - {target, wrapper, os.getpid()}:
            raise RuntimeError("Shared console detected. No stop signal sent.")
        if not kernel.GenerateConsoleCtrlEvent(0, 0):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.FreeConsole()


if __name__ == "__main__":
    interrupt(*map(int, sys.argv[1:]))
