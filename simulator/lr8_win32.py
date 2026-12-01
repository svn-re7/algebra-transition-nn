"""Штатные сообщения Windows для отдельного экземпляра LR8."""

import ctypes
import time
from ctypes import wintypes


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ENUM_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
LRESULT = ctypes.c_ssize_t
DWORD_PTR = ctypes.c_size_t


class ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
        ("heap", DWORD_PTR), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
        ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
        ("name", wintypes.WCHAR * 260),
    ]


def kernel_function(name, result, *parameters):
    function = getattr(kernel32, name)
    function.restype = result
    function.argtypes = parameters
    return function


process_snapshot = kernel_function("CreateToolhelp32Snapshot", wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD)
first_process = kernel_function("Process32FirstW", wintypes.BOOL, wintypes.HANDLE, ctypes.POINTER(ProcessEntry))
next_process = kernel_function("Process32NextW", wintypes.BOOL, wintypes.HANDLE, ctypes.POINTER(ProcessEntry))
close_handle = kernel_function("CloseHandle", wintypes.BOOL, wintypes.HANDLE)


def process_ids(name):
    handle = process_snapshot(2, 0)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = ProcessEntry()
        entry.size = ctypes.sizeof(entry)
        pids = set()
        found = first_process(handle, ctypes.byref(entry))
        while found:
            if entry.name.casefold() == name.casefold():
                pids.add(entry.pid)
            found = next_process(handle, ctypes.byref(entry))
        return pids
    finally:
        close_handle(handle)


def bind(name, result, *parameters):
    function = getattr(user32, name)
    function.restype = result
    function.argtypes = parameters
    return function


get_window_thread_process_id = bind(
    "GetWindowThreadProcessId", wintypes.DWORD, wintypes.HWND,
    ctypes.POINTER(wintypes.DWORD),
)
get_class_name = bind(
    "GetClassNameW", ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int,
)
get_window_text = bind(
    "GetWindowTextW", ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int,
)
get_window_rect = bind(
    "GetWindowRect", wintypes.BOOL, wintypes.HWND, ctypes.POINTER(wintypes.RECT),
)
get_client_rect = bind(
    "GetClientRect", wintypes.BOOL, wintypes.HWND, ctypes.POINTER(wintypes.RECT),
)
enum_windows = bind("EnumWindows", wintypes.BOOL, ENUM_PROC, wintypes.LPARAM)
enum_child_windows = bind(
    "EnumChildWindows", wintypes.BOOL, wintypes.HWND, ENUM_PROC, wintypes.LPARAM,
)
is_window_visible = bind("IsWindowVisible", wintypes.BOOL, wintypes.HWND)
is_window_enabled = bind("IsWindowEnabled", wintypes.BOOL, wintypes.HWND)
get_parent = bind("GetParent", wintypes.HWND, wintypes.HWND)
send_message_timeout = bind(
    "SendMessageTimeoutW", LRESULT, wintypes.HWND, wintypes.UINT,
    wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT,
    ctypes.POINTER(DWORD_PTR),
)
post_message = bind(
    "PostMessageW", wintypes.BOOL, wintypes.HWND, wintypes.UINT,
    wintypes.WPARAM, wintypes.LPARAM,
)
send_message = bind(
    "SendMessageW", LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
    wintypes.LPARAM,
)


def window_pid(handle):
    pid = wintypes.DWORD()
    get_window_thread_process_id(handle, ctypes.byref(pid))
    return pid.value


def class_name(handle):
    value = ctypes.create_unicode_buffer(256)
    get_class_name(handle, value, len(value))
    return value.value


def caption(handle):
    value = ctypes.create_unicode_buffer(512)
    get_window_text(handle, value, len(value))
    return value.value


def rect(handle, client=False):
    box = wintypes.RECT()
    get_rect = get_client_rect if client else get_window_rect
    if not get_rect(handle, ctypes.byref(box)):
        raise ctypes.WinError(ctypes.get_last_error())
    return box.left, box.top, box.right, box.bottom


def windows(pid):
    found = []

    @ENUM_PROC
    def collect(handle, _):
        if window_pid(handle) == pid:
            found.append(handle)
        return True

    enum_windows(collect, 0)
    return found


def descendants(parent, direct=False):
    found = []

    @ENUM_PROC
    def collect(handle, _):
        if not direct or get_parent(handle) == parent:
            found.append(handle)
        return True

    enum_child_windows(parent, collect, 0)
    return found


def message(handle, code, wparam=0, lparam=0, timeout_ms=3000):
    result = DWORD_PTR()
    if not send_message_timeout(
        handle, code, wparam, lparam, 0x0002, timeout_ms, ctypes.byref(result)
    ):
        raise TimeoutError(f"сообщение {code:#x} для окна {handle} не обработано")
    return ctypes.c_ssize_t(result.value).value


def text(handle, timeout_ms=1000):
    value = ctypes.create_unicode_buffer(512)
    message(handle, 0x000D, len(value), ctypes.addressof(value), timeout_ms)
    return value.value


def set_text(handle, value):
    buffer = ctypes.create_unicode_buffer(str(value))
    message(handle, 0x000C, 0, ctypes.addressof(buffer))


def click(handle, x=None, y=None):
    if x is None or y is None:
        _, _, width, height = rect(handle, client=True)
        x, y = width // 2, height // 2
    position = (x & 0xFFFF) | ((y & 0xFFFF) << 16)
    post_message(handle, 0x0201, 0x0001, position)
    post_message(handle, 0x0202, 0, position)


def wait_for(predicate, description, timeout_s=10):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.10)
    raise TimeoutError(f"не удалось дождаться: {description}")
