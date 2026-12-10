import math
import time
import tracemalloc


def measure(size, trials, prepare, run):
    if not 1 <= size <= 50_000 or not 1 <= trials <= 100:
        raise ValueError("size or trial count outside supported range")
    inputs = prepare(size)
    durations = []
    tracemalloc.start()
    try:
        for _ in range(trials):
            started = time.perf_counter()
            run(inputs)
            durations.append(time.perf_counter() - started)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    durations.sort()
    return {
        "items": size,
        "trials": trials,
        "items_per_second": size * trials / sum(durations),
        "p95_ms": durations[math.ceil(trials * .95) - 1] * 1000,
        "peak_bytes": peak,
    }
