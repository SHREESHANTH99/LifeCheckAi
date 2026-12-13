from collections import OrderedDict
from threading import Lock
from time import monotonic


class TTLCache:
    def __init__(self, capacity: int, seconds: float):
        self.capacity = capacity
        self.seconds = seconds
        self.entries = OrderedDict()
        self.lock = Lock()

    def get(self, key):
        with self.lock:
            entry = self.entries.pop(key, None)
            if entry is None or entry[0] <= monotonic():
                return None
            self.entries[key] = entry
            return entry[1]

    def put(self, key, value):
        with self.lock:
            self.entries.pop(key, None)
            self.entries[key] = (monotonic() + self.seconds, value)
            if len(self.entries) > self.capacity:
                self.entries.popitem(last=False)

    def clear(self):
        with self.lock:
            self.entries.clear()
