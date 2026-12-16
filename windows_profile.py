"""Short paths for Windows Godot exports without moving saved data."""

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import struct
from tempfile import mkdtemp


MAX_LEGACY_PATH = 259  # MAX_PATH includes the terminating NUL.
SAVE_NAME_HEADROOM = 96
IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003
FSCTL_SET_REPARSE_POINT = 0x000900A4


def path_units(path):
    return len(os.fspath(path).encode("utf-16-le", errors="surrogatepass")) // 2


def needs_profile_alias(profile):
    return path_units(profile / "Roaming" / "GodotExplorer") + SAVE_NAME_HEADROOM > MAX_LEGACY_PATH


def _make_junction(link, target):
    if len(target.drive) != 2:
        raise OSError("A profile junction requires a local Windows volume")

    # Mount-point offsets and lengths are byte counts, independent of Unicode character count.
    substitute = ("\\??\\" + str(target)).encode("utf-16-le")
    display = str(target).encode("utf-16-le")
    names = substitute + b"\0\0" + display + b"\0\0"
    mount = struct.pack("<HHHH", 0, len(substitute), len(substitute) + 2, len(display)) + names
    data = struct.pack("<IHH", IO_REPARSE_TAG_MOUNT_POINT, len(mount), 0) + mount

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    control = kernel.DeviceIoControl
    control.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                        wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID)
    control.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    # OPEN_EXISTING | FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_BACKUP_SEMANTICS.
    handle = create(str(link), 0x40000000, 7, None, 3, 0x02200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        buffer = ctypes.create_string_buffer(data)
        written = wintypes.DWORD()
        if not control(handle, FSCTL_SET_REPARSE_POINT, buffer, len(data), None, 0, ctypes.byref(written), None):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(handle)


class ProfileAlias:
    def __init__(self, target, temporary_root=None):
        self.directory = Path(mkdtemp(prefix="ge-", dir=temporary_root))
        self.path = self.directory / "p"
        try:
            if needs_profile_alias(self.path):
                raise OSError("Windows temporary directory is also too long for this Godot export")
            self.path.mkdir()
            _make_junction(self.path, target)
            if self.path.resolve(strict=True) != target:
                raise OSError("Profile junction did not resolve to the selected profile")
        except Exception:
            self.close()
            raise

    def close(self):
        # rmdir on the mount point removes the link itself, even if the target has files.
        for directory in (self.path, self.directory):
            try:
                directory.rmdir()
            except FileNotFoundError:
                pass
