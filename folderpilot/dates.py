"""Finder's Date Added, which macOS rewrites whenever a file enters another folder.

A rename keeps the creation and modification dates but not this one, so a file that
was moved and restored would look new. Everything here is best effort: a volume that
does not store the date must never stop a move or an Undo.
"""
import ctypes
import os
import struct
import sys

_ADDED = 0x10000000  # ATTR_CMN_ADDEDTIME
_NOFOLLOW = 1        # FSOPT_NOFOLLOW


class _AttrList(ctypes.Structure):
    _fields_ = [('bitmapcount', ctypes.c_ushort), ('reserved', ctypes.c_ushort),
                ('commonattr', ctypes.c_uint32), ('volattr', ctypes.c_uint32),
                ('dirattr', ctypes.c_uint32), ('fileattr', ctypes.c_uint32), ('forkattr', ctypes.c_uint32)]


def _function(name, options):
    if sys.platform != 'darwin':
        return None
    func = getattr(ctypes.CDLL(None, use_errno=True), name, None)
    if func is not None:
        func.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.POINTER(_AttrList),
                         ctypes.c_void_p, ctypes.c_size_t, options]
        func.restype = ctypes.c_int
    return func


def read_added(fd, name):
    """Return (seconds, nanoseconds) for an entry of an open folder, or None."""
    func = _function('getattrlistat', ctypes.c_ulong)
    if func is None:
        return None
    buffer = ctypes.create_string_buffer(20)
    request = _AttrList(5, 0, _ADDED)
    if func(fd, os.fsencode(name), ctypes.byref(request), buffer, len(buffer), _NOFOLLOW) != 0:
        return None
    length, seconds, nanoseconds = struct.unpack('=Iqq', buffer.raw)
    return (seconds, nanoseconds) if length == 20 and seconds > 0 else None


def write_added(fd, name, value):
    """Set the date on an entry of an open folder. Return whether it worked."""
    func = _function('setattrlistat', ctypes.c_uint32)
    if func is None or not value:
        return False
    data = struct.pack('=qq', *value)
    request = _AttrList(5, 0, _ADDED)
    return func(fd, os.fsencode(name), ctypes.byref(request), data, len(data), _NOFOLLOW) == 0
