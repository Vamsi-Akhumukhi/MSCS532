"""Compare linked-node traversal with a contiguous array scan.

Install dependencies:
    python -m pip install numpy numba

Run:
    python hpc_locality_benchmark.py

The program prints medians and writes raw samples to hpc_locality_results.csv.
"""

import argparse
import csv
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import numba
import numpy as np
from numba import njit


SIZES = (4_096, 65_536, 1_048_576)
TRIALS = 9
VALUE_PERIOD = 1_024
NODE_TYPE = np.dtype([("value", np.int64), ("next_index", np.int64)])


@njit
def sum_array(values):
    """Sum contiguous 64-bit integers in index order."""
    total = 0
    for i in range(values.size):
        total += values[i]
    return total


@njit
def sum_linked(nodes, head):
    """Follow each node's next index until reaching the end marker."""
    total = 0
    index = head
    while index != -1:
        total += nodes[index]["value"]
        index = nodes[index]["next_index"]
    return total


def build_linked(values, positions):
    """Store the same logical sequence in the supplied physical positions."""
    nodes = np.empty(values.size, dtype=NODE_TYPE)
    nodes["value"][positions] = values
    nodes["next_index"][positions[:-1]] = positions[1:]
    nodes["next_index"][positions[-1]] = -1
    return nodes, int(positions[0])


def time_scans(scan, args, scans, expected):
    """Return average nanoseconds per scan for one timed batch."""
    total = 0
    start = perf_counter_ns()
    for _ in range(scans):
        total += scan(*args)
    elapsed = perf_counter_ns() - start

    if total != expected * scans:
        raise RuntimeError("Timed checksum mismatch")
    return elapsed / scans


def benchmark(size, rng):
    """Prepare equivalent inputs and collect paired timing samples."""
    positions = np.arange(size, dtype=np.int64)
    values = positions % VALUE_PERIOD
    ordered_nodes = build_linked(values, positions)
    shuffled_nodes = build_linked(values, rng.permutation(positions))

    methods = [
        ("Ordered links", sum_linked, ordered_nodes),
        ("Shuffled links", sum_linked, shuffled_nodes),
        ("Contiguous array", sum_array, (values,)),
    ]

    # Compute the expected sum independently from the repeating input pattern.
    periods, tail = divmod(size, VALUE_PERIOD)
    expected = periods * VALUE_PERIOD * (VALUE_PERIOD - 1) // 2
    expected += tail * (tail - 1) // 2
    scans = max(1, 262_144 // size)
    samples = {name: [] for name, _, _ in methods}

    # Compile the Numba functions and check the results before timing.
    for name, scan, args in methods:
        if scan(*args) != expected:
            raise RuntimeError(f"Warm-up checksum mismatch for {name}")

    for trial in range(TRIALS):
        # Rotate the starting method so each gets the first slot equally often.
        start_index = trial % len(methods)
        for name, scan, args in methods[start_index:] + methods[:start_index]:
            samples[name].append(time_scans(scan, args, scans, expected))

    return samples, scans, expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=Path("hpc_locality_results.csv"))
    csv_path = parser.parse_args().csv
    rng = np.random.default_rng(42)

    print(f"NumPy {np.__version__}, Numba {numba.__version__}")
    print(f"Medians of {TRIALS} trials. All timings are in microseconds per scan.")
    print(f"{'Elements':>11} {'Ordered':>11} {'Shuffled':>11} {'Array':>11}"
          f" {'Ordered/array':>14} {'Shuffled/array':>15}")

    with csv_path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.writer(output)
        writer.writerow(["elements", "method", "trial", "scans_per_trial",
                         "expected_sum", "ns_per_scan"])
        for size in SIZES:
            samples, scans, checksum = benchmark(size, rng)
            for name, timings in samples.items():
                for trial, ns in enumerate(timings, start=1):
                    writer.writerow([size, name, trial, scans, checksum, f"{ns:.3f}"])

            ordered, shuffled, array = [
                median(timings) / 1_000 for timings in samples.values()
            ]
            print(f"{size:>11,} {ordered:>11.2f} {shuffled:>11.2f} {array:>11.2f}"
                  f" {ordered / array:>13.2f}x {shuffled / array:>14.2f}x")

    print(f"All checksum checks passed. Raw trials saved to {csv_path.resolve()}")


if __name__ == "__main__":
    main()
