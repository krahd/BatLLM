"""Read and update BatLLM's generic password in the macOS default Keychain."""
import ctypes as ct
import sys

_SERVICE = b"BatLLM OpenAI"
_ACCOUNT = b"OpenAI API key"
_ITEM = (None, len(_SERVICE), _SERVICE, len(_ACCOUNT), _ACCOUNT)


def _frameworks():
    if sys.platform != "darwin":
        raise ValueError("Keychain is available on macOS.")
    security = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
    core = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    pointer = ct.c_void_p
    length = ct.c_uint32
    text = ct.c_char_p
    item = [pointer, length, text, length, text]
    security.SecKeychainFindGenericPassword.argtypes = item + [
        ct.POINTER(length), ct.POINTER(pointer), ct.POINTER(pointer)]
    security.SecKeychainAddGenericPassword.argtypes = item + [length, text, ct.POINTER(pointer)]
    security.SecKeychainItemModifyAttributesAndData.argtypes = [pointer, pointer, length, text]
    security.SecKeychainItemFreeContent.argtypes = [pointer, pointer]
    core.CFRelease.argtypes = [pointer]
    core.CFRelease.restype = None
    return security, core


def _check(status):
    if status == -25300:
        raise ValueError("No OpenAI key was found in BatLLM’s Keychain item.")
    if status:
        raise ValueError(f"Keychain did not complete the operation (status {status}).")


def load_key() -> str:
    """Read BatLLM’s saved API key and release the native result buffer."""
    security, _ = _frameworks()
    data, size = ct.c_void_p(), ct.c_uint32()
    _check(security.SecKeychainFindGenericPassword(
        *_ITEM, ct.byref(size), ct.byref(data), None))
    try:
        return ct.string_at(data, size.value).decode("ascii")
    finally:
        security.SecKeychainItemFreeContent(None, data)


def save_key(key: str) -> None:
    """Create the named generic password or replace its value."""
    if not key or any(not 33 <= ord(c) <= 126 for c in key):
        raise ValueError("Enter a valid API key before saving.")
    security, core = _frameworks()
    data = key.encode("ascii")
    status = security.SecKeychainAddGenericPassword(*_ITEM, len(data), data, None)
    if status == -25299:  # An earlier explicit save created this item.
        ref = ct.c_void_p()
        _check(security.SecKeychainFindGenericPassword(*_ITEM, None, None, ct.byref(ref)))
        try:
            status = security.SecKeychainItemModifyAttributesAndData(ref, None, len(data), data)
        finally:
            core.CFRelease(ref)
    _check(status)
