"""Latency and allocation measurements with disjoint measurement windows."""

import math
from statistics import median
from time import perf_counter_ns
import tracemalloc


def measure(operation, inputs: list, iterations: int, warmups: int) -> dict:
    for index in range(warmups):
        operation(inputs[index % len(inputs)])
    times = []
    for index in range(iterations):
        value = inputs[index % len(inputs)]
        start = perf_counter_ns()
        operation(value)
        times.append(perf_counter_ns() - start)

    tracemalloc.start()
    try:
        for value in inputs:
            operation(value)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return {
        "median_us": median(times) / 1_000,
        "p95_us": sorted(times)[math.ceil(len(times) * 0.95) - 1] / 1_000,
        "peak_traced_python_bytes": peak,
    }
