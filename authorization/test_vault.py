"""Offline tests. Store is an injectable redis-py subset for server fixtures."""
import concurrent.futures
import threading
import time
import unittest
from unittest.mock import Mock, patch

from redis.exceptions import WatchError
import vault
from vault import Vault, VaultError


class Store:
    def __init__(self, clock=time.time):
        self.clock = clock
        self.lock = threading.RLock()
        self.data = {}
        self.deadlines = {}
        self.versions = {}

    def get(self, name):
        with self.lock:
            if name in self.deadlines and self.deadlines[name] <= self.clock():
                self.delete(name)
            return self.data.get(name)

    def set(self, name, value, *, nx=False, xx=False, ex=None, keepttl=False):
        with self.lock:
            present = self.get(name) is not None
            if (nx and present) or (xx and not present):
                return None
            self.data[name] = value
            self.versions[name] = self.versions.get(name, 0) + 1
            if not keepttl:
                self.deadlines.pop(name, None)
            if ex is not None:
                self.deadlines[name] = self.clock() + ex
            return True

    def delete(self, *names):
        with self.lock:
            count = 0
            for name in names:
                if name in self.data:
                    del self.data[name]
                    self.deadlines.pop(name, None)
                    self.versions[name] += 1
                    count += 1
            return count

    def pipeline(self):
        return _Transaction(self)


class _Transaction:
    def __init__(self, store):
        self.store = store
        self.commands = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def watch(self, name):
        with self.store.lock:
            self.store.get(name)
            self.name = name
            self.version = self.store.versions.get(name, 0)

    def get(self, name):
        return self.store.get(name)

    def multi(self):
        self.commands.clear()

    def set(self, *args, **kwargs):
        self.commands.append((args, kwargs))

    def execute(self):
        with self.store.lock:
            self.store.get(self.name)
            if self.version != self.store.versions.get(self.name, 0):
                raise WatchError()
            return [self.store.set(*args, **kwargs) for args, kwargs in self.commands]


_KEY = "synthetic-high-entropy-key-only-in-tests"
_FIRST = "example-refresh-first"
_SECOND = "example-refresh-second"
_ACCESS = "example-access"


def _reply(refresh=_SECOND, ttl=3600):
    return dict(access_token=_ACCESS, refresh_token=refresh, expires_in=ttl)


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.now = 1_900_000_000
        self.store = Store(lambda: self.now)
        clock = patch.object(vault, "time")
        clock.start().time.side_effect = self.store.clock
        self.addCleanup(clock.stop)
        self.vault = Vault(self.store, _KEY)
        self.handle = self.vault.issue(_FIRST)
        self.name, = self.store.data

    def failure(self, status, func, *args):
        with self.assertRaises(VaultError) as error:
            func(*args)
        self.assertEqual(error.exception.status, status)
        for private in (_KEY, self.handle, _ACCESS, _FIRST, _SECOND):
            self.assertNotIn(private, repr(error.exception))

    def test_issue_rotation_short_replay_cache_restart_and_expiry(self):
        self.assertRegex(self.handle, r"^bc2_[a-zA-Z0-9_-]{43}$")
        self.assertEqual(self.store.deadlines[self.name], self.now + 60 * 86400)
        exchange = Mock(return_value=_reply())
        self.now += 70
        result = self.vault.renew(self.handle, exchange)
        self.assertEqual(result, _reply(self.handle))
        self.assertEqual(self.store.deadlines[self.name], self.now + 60 * 86400)
        self.assertEqual(self.store.deadlines[self.name + ":reply"], self.now + 30)
        self.now += 8
        reopened = Vault(self.store, _KEY)
        self.assertEqual(reopened.renew(self.handle, exchange), _reply(self.handle,3592))
        exchange.assert_called_once_with(_FIRST)
        self.now += 22
        deadline = self.store.deadlines[self.name]
        self.assertEqual(reopened.renew(self.handle, exchange), _reply(self.handle))
        self.assertEqual(exchange.call_count, 2)
        exchange.assert_called_with(_SECOND)
        self.assertEqual(deadline, self.store.deadlines[self.name])
        for private in (_KEY, self.handle, _FIRST, _SECOND, _ACCESS):
            self.assertNotIn(private, repr(self.store.data))
            self.assertNotIn(private, repr(reopened))
        self.now = deadline
        self.failure(401, reopened.renew, self.handle, exchange)
        self.assertEqual(exchange.call_count, 2)

    def test_short_access_never_returned_after_expiry(self):
        callback = Mock(return_value=_reply(ttl=2))
        self.vault.renew(self.handle, callback)
        self.now += 1
        self.assertEqual(self.vault.renew(self.handle, callback)["expires_in"], 1)
        self.now += 1
        self.assertEqual(self.vault.renew(self.handle, callback)["expires_in"], 2)
        callback.assert_called_with(_SECOND)
        self.assertEqual(callback.call_count, 2)

    def test_wrong_key_or_swapped_ciphertext_never_reaches_exchange(self):
        exchange = Mock()
        wrong = Vault(self.store, _KEY + "other")
        self.failure(502, wrong.renew, self.handle, exchange)
        other = self.vault.issue(_SECOND)
        alternate, = set(self.store.data) - {self.name}
        self.store.data[alternate] = self.store.data[self.name]
        self.failure(502, self.vault.renew, other, exchange)
        self.store.data[self.name] = b"invalid"
        self.failure(502, self.vault.renew, self.handle, exchange)
        exchange.assert_not_called()

    def test_revoke_is_idempotent_and_scoped_to_one_device(self):
        other = self.vault.issue(_SECOND)
        self.store.set("other-app", b"unrelated")
        self.vault.renew(self.handle, lambda _: _reply())
        for _ in range(2):
            self.vault.revoke(self.handle)
        self.assertNotIn(self.name + ":reply", self.store.data)
        self.assertEqual(self.store.get("other-app"), b"unrelated")
        self.failure(401, self.vault.renew, self.handle, None)
        self.assertEqual(self.vault.renew(other, lambda _: _reply()), _reply(other))

    def test_concurrent_dedup_and_revoke_cannot_resurrect_grant(self):
        started = threading.Event()
        release = threading.Event()
        def hold(refresh):
            started.set()
            release.wait(3)
            return _reply()
        duplicate = Mock()
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.vault.renew, self.handle, hold)
            try:
                self.assertTrue(started.wait(1))
                second = Vault(self.store, _KEY)
                self.failure(429, second.renew, self.handle, duplicate)
                second.revoke(self.handle)
            finally:
                release.set()
            self.failure(401, future.result, 2)
        self.assertEqual(self.store.data, {})
        duplicate.assert_not_called()

    def test_conflicting_redis_write_before_reservation_never_calls_exchange(self):
        exchange = Mock(return_value=_reply())
        transaction = self.store.pipeline()
        execute = transaction.execute
        def conflict():
            self.store.set(self.name, self.store.data[self.name], xx=True, keepttl=True)
            return execute()
        transaction.execute = conflict
        with patch.object(self.store, "pipeline", return_value=transaction):
            self.failure(429, self.vault.renew, self.handle, exchange)
        exchange.assert_not_called()
        self.assertEqual(self.vault.renew(self.handle, exchange), _reply(self.handle))
        exchange.assert_called_once_with(_FIRST)

    def test_cache_from_another_device_cannot_be_read(self):
        second = self.vault.issue(_SECOND)
        other, = set(self.store.data) - {self.name}
        self.vault.renew(self.handle, lambda _: _reply())
        self.store.set(other + ":reply", self.store.get(self.name + ":reply"), ex=30)
        callback = Mock()
        self.failure(502, self.vault.renew, second, callback)
        callback.assert_not_called()

    def test_upstream_failure_retains_deadline_401_erases_and_no_details_leak(self):
        deadline = self.store.deadlines[self.name]
        for status in (429, 502, 401):
            self.now += 600
            error = RuntimeError(_FIRST + _KEY)
            error.status = status
            self.failure(status, self.vault.renew, self.handle, Mock(side_effect=error))
            if status != 401:
                self.assertEqual(self.store.deadlines[self.name], deadline)
        self.assertEqual(self.store.data, {})
        self.failure(401, self.vault.renew, self.handle, None)

    def test_backend_failure_is_closed_and_no_credential_replay_after_rotation(self):
        self.failure(502, Vault, None, _KEY)
        self.failure(502, Vault, self.store, "short")
        with patch.object(self.store, "set", side_effect=OSError(_FIRST)):
            self.failure(502, self.vault.issue, _FIRST)
        def unavailable(refresh):
            self.store.pipeline = Mock(side_effect=OSError(_FIRST))
            return _reply()
        with patch.object(self.store, "pipeline", self.store.pipeline):
            self.failure(502, self.vault.renew, self.handle, unavailable)
        self.now += 61
        callback = Mock()
        self.failure(401, self.vault.renew, self.handle, callback)
        callback.assert_not_called()

    def test_malformed_grants_and_unsafe_response_are_rejected(self):
        for handle in (None, _FIRST, self.handle + "\n", self.handle[:-1], "bc2_" + "!"*43):
            self.failure(401, self.vault.renew, handle, None)
            self.failure(401, self.vault.revoke, handle)
        for token in (None, "", "abc\ndef", "a"*8193):
            self.failure(502, self.vault.issue, token)
        for bad in (_reply(ttl=True), _reply(ttl=0), _reply(_ACCESS), {},
                    dict(_reply(), access_token=_FIRST)):
            handle = self.vault.issue(_FIRST)
            self.failure(502, self.vault.renew, handle, Mock(return_value=bad))


if __name__ == "__main__":
    unittest.main()
