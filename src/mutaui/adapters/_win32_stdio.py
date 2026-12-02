"""Write launch-command output through an inherited Windows standard handle."""

from __future__ import annotations


def write_standard_handle(
    payload: bytes, *, error: bool = False
) -> None:  # mutaui-native-body: win32.win32_stdio.write_standard_handle
    """Write all bytes without taking ownership of the process's standard handle."""
    import ctypes
    from ctypes import wintypes

    kernel32 = vars(ctypes)["WinDLL"]("kernel32", use_last_error=True)
    get_handle = kernel32.GetStdHandle
    get_handle.argtypes = [wintypes.DWORD]
    get_handle.restype = wintypes.HANDLE
    write_file = kernel32.WriteFile
    write_file.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    write_file.restype = wintypes.BOOL

    handle = get_handle(0xFFFFFFF4 if error else 0xFFFFFFF5)
    if handle in (None, 0, ctypes.c_void_p(-1).value):
        raise OSError("No inherited standard stream handle is available.")
    buffer = ctypes.create_string_buffer(payload)
    offset = 0
    while offset < len(payload):
        remaining = min(len(payload) - offset, 0xFFFFFFFF)
        written = wintypes.DWORD()
        if not write_file(
            handle, ctypes.byref(buffer, offset), remaining, ctypes.byref(written), None
        ):
            raise OSError("Cannot write to the inherited standard stream.")
        if not 0 < written.value <= remaining:
            raise OSError("The inherited standard stream did not accept the complete output.")
        offset += written.value
