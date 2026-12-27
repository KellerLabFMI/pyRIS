"""Which program has a UDP port of this computer, and at which network card another device is reached.

Windows lets a program open a port at one network card although another program has the same port at all of them, and tells neither. So it is asked for its list of
open ports. Linux refuses the second program by itself.
"""

from __future__ import annotations

import os
import socket
import struct
import sys

SMALL, IN_USE_BY = 122, 1  # ERROR_INSUFFICIENT_BUFFER, UDP_TABLE_OWNER_PID
MAY_ASK = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION


def own_address(device: str, port: int) -> str:
    """The address of this computer at the network card that leads to the device. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((device, port))
        return s.getsockname()[0]


def program_at(address: str, port: int) -> str:
    """The program that has the port at this address or at all addresses. Empty: none, or it is not known."""
    if sys.platform != "win32":
        return ""
    for family in (socket.AF_INET, socket.AF_INET6):  # a program that listens to both kinds of addresses is only in the second list
        for pid in owners(_table(family), family, address, port):
            return _name(pid)
    return ""


def owners(table: bytes, family: int, address: str, port: int) -> list[int]:
    """The numbers of the programs, from a MIB_UDPTABLE_OWNER_PID or MIB_UDP6TABLE_OWNER_PID."""
    if len(table) < 4:
        return []
    row = struct.Struct("<4s2sxxI" if family == socket.AF_INET else "<16s4x2sxxI")  # address, port as in the network, number of the program
    ours = socket.inet_aton(address)
    if family == socket.AF_INET:
        clash = (bytes(4), ours)
    else:
        clash = (bytes(16), bytes(10) + b"\xff\xff" + ours)
    count, = struct.unpack_from("<I", table)
    rows = (row.unpack_from(table, 4 + k * row.size) for k in range(count))
    return [pid for where, at, pid in rows if where in clash and at == struct.pack(">H", port)]


def _table(family: int) -> bytes:
    import ctypes
    from ctypes import wintypes

    ask = ctypes.WinDLL("iphlpapi").GetExtendedUdpTable
    ask.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL, wintypes.ULONG, ctypes.c_int, wintypes.ULONG]
    ask.restype = wintypes.DWORD
    size = wintypes.DWORD(1 << 14)
    for _ in range(5):  # it may grow between two calls
        table = ctypes.create_string_buffer(size.value)
        status = ask(table, ctypes.byref(size), False, int(family), IN_USE_BY, 0)
        if status != SMALL:
            return b"" if status else table.raw
    return b""


def _name(pid: int) -> str:
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    if handle := kernel.OpenProcess(MAY_ASK, False, pid):
        try:
            name, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            if kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)):
                return os.path.basename(name.value)
        finally:
            kernel.CloseHandle(handle)
    return f"program number {pid} in the Task Manager"
