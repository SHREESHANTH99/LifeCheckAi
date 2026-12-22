from collections import Counter
import json
import logging
from threading import RLock
from time import time

from redis import Redis as LocalRedis
from upstash_redis import Redis as UpstashRedis

from lifecheckai.backend.app.config import REDIS_URL, UPSTASH_REDIS_REST_TOKEN, UPSTASH_REDIS_REST_URL

logger = logging.getLogger(__name__)
PREFIX = "lifecheck:v2:"
SNAPSHOT_TTL = 300
HISTORY_TTL = 86400 * 7
VOTE_SCRIPT = """
if redis.call('EXISTS', KEYS[1]) == 0 then return -1 end
redis.call('SADD', KEYS[2], ARGV[1])
redis.call('PEXPIRE', KEYS[2], redis.call('PTTL', KEYS[1]))
return redis.call('SCARD', KEYS[2])
"""
LIST_SCRIPT = """
redis.call('RPUSH', KEYS[1], ARGV[1])
redis.call('LTRIM', KEYS[1], -tonumber(ARGV[2]), -1)
redis.call('EXPIRE', KEYS[1], ARGV[3])
"""


class StateStore:
    def __init__(self):
        self.client = None
        try:
            if UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN:
                self.client = UpstashRedis(
                    UPSTASH_REDIS_REST_URL, UPSTASH_REDIS_REST_TOKEN,
                    rest_retries=0, allow_telemetry=False,
                )
            elif REDIS_URL:
                self.client = LocalRedis.from_url(REDIS_URL, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)
        except ValueError:
            logger.warning("Redis configuration is invalid. Using local state.")
        self.memory = {}
        self.lock = RLock()
        self.retry_after = 0.0

    def _remote(self, call, *args, **kwargs):
        if self.client is None or time() < self.retry_after:
            return False, None
        try:
            return True, call(self.client, *args, **kwargs)
        except Exception:
            self.retry_after = time() + 15
            logger.warning("Redis unavailable. Using local state for the next 15 seconds.")
            return False, None

    @staticmethod
    def _decode(value):
        if isinstance(value, (str, bytes)):
            try:
                return json.loads(value)
            except (ValueError, UnicodeError):
                return None
        return value

    def _prune(self):
        now = time()
        for key in list(self.memory):
            if self.memory[key][0] <= now:
                del self.memory[key]

    def _memory_put(self, key, value, ttl):
        self.memory.pop(key, None)
        if len(self.memory) >= 2000:
            self.memory.pop(next(iter(self.memory)))
        self.memory[key] = (time() + ttl, value)

    def put(self, name, value, ttl):
        key = PREFIX + name
        payload = json.dumps(value, ensure_ascii=False, allow_nan=False)
        self._remote(lambda redis: redis.set(key, payload, ex=ttl))
        with self.lock:
            self._prune()
            self._memory_put(key, value, ttl)

    def get(self, name):
        key = PREFIX + name
        ok, value = self._remote(lambda redis: redis.get(key))
        if ok and (decoded := self._decode(value)) is not None:
            return decoded
        with self.lock:
            self._prune()
            return self.memory.get(key, (None, None))[1]

    def items(self, namespace):
        prefix = PREFIX + namespace + ":"

        def scan(redis):
            cursor = 0
            result = []
            while True:
                cursor, keys = redis.scan(cursor, match=prefix + "*", count=100)
                if keys:
                    values = redis.mget(*keys) if isinstance(redis, UpstashRedis) else redis.mget(keys)
                    result.extend(item for value in values if isinstance(item := self._decode(value), dict))
                if int(cursor) == 0:
                    return result

        ok, items = self._remote(scan)
        if ok:
            return items
        with self.lock:
            self._prune()
            return [value for key, (_, value) in self.memory.items() if key.startswith(prefix)]

    def _eval(self, script, keys, args):
        return self._remote(
            lambda redis: redis.eval(script, keys, args) if isinstance(redis, UpstashRedis)
            else redis.eval(script, len(keys), *keys, *args)
        )

    def append(self, name, value, limit, ttl=HISTORY_TTL):
        key = PREFIX + name
        payload = json.dumps(value, ensure_ascii=False, allow_nan=False)
        self._eval(LIST_SCRIPT, [key], [payload, str(limit), str(ttl)])
        with self.lock:
            self._prune()
            existing = self.memory.get(key, (None, []))[1]
            self._memory_put(key, (existing + [value])[-limit:], ttl)

    def history(self, name, limit):
        key = PREFIX + name
        ok, rows = self._remote(lambda redis: redis.lrange(key, -limit, -1))
        if ok:
            return [item for row in rows if (item := self._decode(row)) is not None]
        with self.lock:
            self._prune()
            return self.memory.get(key, (None, []))[1][-limit:]

    def vote(self, report_id, session_id):
        report_key = PREFIX + "report:" + report_id
        voter_key = PREFIX + "voters:" + report_id
        ok, count = self._eval(VOTE_SCRIPT, [report_key, voter_key], [session_id])
        if ok and int(count) < 0:
            return None

        with self.lock:
            self._prune()
            report = self.memory.get(report_key)
            if report:
                voters = self.memory.setdefault(voter_key, (report[0], set()))[1]
                voters.add(session_id)
                if not ok:
                    count = len(voters)
            elif not ok:
                return None
        row = self.get("report:" + report_id)
        return {**row, "upvotes": int(count)} if row else None

    def vote_count(self, report_id):
        key = PREFIX + "voters:" + report_id
        ok, count = self._remote(lambda redis: redis.scard(key))
        if ok:
            return int(count)
        with self.lock:
            self._prune()
            return len(self.memory.get(key, (None, set()))[1])

    def connected(self):
        ok, value = self._remote(lambda redis: redis.ping())
        return bool(ok and value)


state_store = StateStore()
counts = Counter()
counter_lock = RLock()


def save_city_data(city: str, snapshot: dict) -> bool:
    row = {"city": city, "data": snapshot, "timestamp": time()}
    state_store.put("city:" + city, row, SNAPSHOT_TTL)
    return True


def get_city_data(city: str) -> dict | None:
    row = state_store.get("city:" + city)
    with counter_lock:
        counts["hits" if row else "misses"] += 1
    return row["data"] if row else None


def get_all_cities() -> list[dict]:
    return [
        {**row, "age_seconds": max(0, int(time() - row["timestamp"]))}
        for row in state_store.items("city")
    ]


def record_provider(provider: str) -> None:
    with counter_lock:
        counts["provider:" + provider] += 1


def state_metrics() -> dict:
    connected = state_store.connected()
    with counter_lock:
        return {
            "redis_connected": connected,
            "cache_hits": counts["hits"],
            "cache_misses": counts["misses"],
            "llm_provider_counts": {
                key.removeprefix("provider:"): value for key, value in counts.items() if key.startswith("provider:")
            },
        }
