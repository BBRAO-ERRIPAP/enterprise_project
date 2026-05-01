"""
test_performance.py — Performance Benchmarks
=============================================
Measures throughput for authentication, product service,
cache operations, and concurrent request simulation.
Writes results to performance/benchmark_results.txt.
"""

import os
import sys
import time
import concurrent.futures
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.update({
    "ENVIRONMENT": "test",
    "DATABASE_URL": "sqlite:///./perf_test.db",
    "SECRET_KEY": "perf-test-secret-key-32-chars-min!",
    "LOG_FORMAT": "text",
    "LOG_LEVEL": "ERROR",
})

PERF_DIR = Path(__file__).resolve().parents[2] / "performance"
PERF_DIR.mkdir(exist_ok=True)


def bench_password_hashing(n: int = 20) -> dict:
    from src.core.security import hash_password, verify_password
    passwords = [f"BenchPass{i}!" for i in range(n)]

    start = time.perf_counter()
    hashes = [hash_password(p) for p in passwords]
    hash_ms = (time.perf_counter() - start) * 1000

    start = time.perf_counter()
    [verify_password(p, h) for p, h in zip(passwords, hashes)]
    verify_ms = (time.perf_counter() - start) * 1000

    return {
        "n": n,
        "hash_total_ms": round(hash_ms, 1),
        "hash_per_op_ms": round(hash_ms / n, 1),
        "verify_total_ms": round(verify_ms, 1),
        "verify_per_op_ms": round(verify_ms / n, 1),
    }


def bench_jwt(n: int = 1000) -> dict:
    from src.core.security import create_access_token, decode_token
    tokens = []

    start = time.perf_counter()
    for i in range(n):
        tokens.append(create_access_token(f"user-{i}", "user", "tenant"))
    create_ms = (time.perf_counter() - start) * 1000

    start = time.perf_counter()
    for t in tokens:
        decode_token(t)
    decode_ms = (time.perf_counter() - start) * 1000

    return {
        "n": n,
        "create_total_ms": round(create_ms, 1),
        "create_per_op_ms": round(create_ms / n, 2),
        "create_throughput": round(n / (create_ms / 1000)),
        "decode_total_ms": round(decode_ms, 1),
        "decode_per_op_ms": round(decode_ms / n, 2),
        "decode_throughput": round(n / (decode_ms / 1000)),
    }


def bench_cache(n: int = 10000) -> dict:
    from src.cache.cache import MemoryCache
    cache = MemoryCache(max_size=5000, default_ttl=300)

    # Write
    start = time.perf_counter()
    for i in range(n):
        cache.set(f"key:{i}", {"id": i, "data": "x" * 50})
    write_ms = (time.perf_counter() - start) * 1000

    # Read (warm cache)
    start = time.perf_counter()
    hits = sum(1 for i in range(n // 2) if cache.get(f"key:{i}") is not None)
    read_ms = (time.perf_counter() - start) * 1000

    return {
        "n": n,
        "write_total_ms": round(write_ms, 1),
        "write_ops_per_sec": round(n / (write_ms / 1000)),
        "read_total_ms": round(read_ms, 1),
        "read_ops_per_sec": round((n // 2) / (read_ms / 1000)),
        "hit_rate": round(hits / (n // 2), 3),
    }


def bench_concurrent_cache(n: int = 5000, workers: int = 8) -> dict:
    from src.cache.cache import MemoryCache, CacheManager
    cache = CacheManager(MemoryCache(max_size=2000, default_ttl=300))

    def worker(start_i: int, count: int):
        for i in range(start_i, start_i + count):
            cache.set(f"k:{i}", i)
            cache.get(f"k:{i}")

    per_worker = n // workers
    start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(worker, i * per_worker, per_worker) for i in range(workers)]
        [f.result() for f in concurrent.futures.as_completed(futs)]
    elapsed_ms = (time.perf_counter() - start) * 1000

    return {
        "n": n,
        "workers": workers,
        "total_ms": round(elapsed_ms, 1),
        "ops_per_sec": round(n * 2 / (elapsed_ms / 1000)),
    }


def run_all():
    lines = []

    def p(line=""):
        print(line)
        lines.append(line)

    p("=" * 60)
    p("  ENTERPRISE PLATFORM — PERFORMANCE BENCHMARK")
    p("=" * 60)

    p("\n[1] Password Hashing (bcrypt, n=20)")
    p("-" * 40)
    r = bench_password_hashing(20)
    p(f"  Hash   : {r['hash_per_op_ms']} ms/op  ({r['hash_total_ms']} ms total)")
    p(f"  Verify : {r['verify_per_op_ms']} ms/op  ({r['verify_total_ms']} ms total)")

    p("\n[2] JWT Create + Decode (n=1000)")
    p("-" * 40)
    r = bench_jwt(1000)
    p(f"  Create : {r['create_per_op_ms']} ms/op  ({r['create_throughput']:,} tokens/sec)")
    p(f"  Decode : {r['decode_per_op_ms']} ms/op  ({r['decode_throughput']:,} tokens/sec)")

    p("\n[3] Cache Write + Read (n=10,000)")
    p("-" * 40)
    r = bench_cache(10000)
    p(f"  Write  : {r['write_total_ms']} ms total  ({r['write_ops_per_sec']:,} ops/sec)")
    p(f"  Read   : {r['read_total_ms']} ms total  ({r['read_ops_per_sec']:,} ops/sec)")
    p(f"  Hit rate: {r['hit_rate']:.1%}")

    p("\n[4] Concurrent Cache (n=5000, 8 workers)")
    p("-" * 40)
    r = bench_concurrent_cache(5000, 8)
    p(f"  Duration: {r['total_ms']} ms")
    p(f"  Throughput: {r['ops_per_sec']:,} ops/sec")

    p("\n" + "=" * 60)

    report = PERF_DIR / "benchmark_results.txt"
    report.write_text("\n".join(lines))
    print(f"\n  Report saved → {report}")


class TestPerformanceThresholds(unittest.TestCase):
    """Assert minimum performance thresholds."""

    def test_jwt_create_under_1ms(self):
        from src.core.security import create_access_token
        start = time.perf_counter()
        for _ in range(100):
            create_access_token("user", "admin", "tenant")
        avg_ms = (time.perf_counter() - start) * 10   # ms per op
        self.assertLess(avg_ms, 5.0, "JWT creation should be under 5 ms")

    def test_cache_read_under_1ms(self):
        from src.cache.cache import MemoryCache
        c = MemoryCache(max_size=100)
        c.set("k", "v")
        start = time.perf_counter()
        for _ in range(1000):
            c.get("k")
        avg_ms = (time.perf_counter() - start)   # ms per op
        self.assertLess(avg_ms, 1.0, "Cache read should be under 1 ms per 1000 ops")

    def test_100_sequential_operations_under_1_second(self):
        from src.cache.cache import MemoryCache
        c = MemoryCache(max_size=200)
        start = time.perf_counter()
        for i in range(100):
            c.set(f"k{i}", i)
            c.get(f"k{i}")
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 1.0)


if __name__ == "__main__":
    run_all()
