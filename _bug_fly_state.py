"""Shared holder registry for the bug-fly flag threads, keyed by pid."""
import threading

lock = threading.Lock()
holders: dict[int, dict] = {}
