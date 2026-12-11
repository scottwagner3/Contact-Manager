"""Benchmark pair detection and preview on synthetic imports only."""

import argparse
import tracemalloc
from time import perf_counter

from contact_manager.duplicate_rules import MAX_BUCKET
from contact_manager.merge_planning import analyze
from contact_manager.vcf import inspect

DEFAULT_SIZES = (10, 100, 500, 2500, 10000, 50000)


def fixture(size, scenario):
    records = []
    for i in range(size):
        match scenario:
            case "crowded":
                identity = 0
            case "packed":
                identity = i // MAX_BUCKET
            case _:
                identity = i - 1 if i % 10 == 1 else i
        records.append(
            f"BEGIN:VCARD\r\nVERSION:4.0\r\nFN:Synthetic Contact {identity}\r\n"
            f"EMAIL:fixture{identity}@example.invalid\r\nNOTE:Fixture record {i}\r\nEND:VCARD\r\n".encode("ascii")
        )
    result = inspect(b"".join(records))
    if not result.exportable or len(result.cards) != size:
        raise ValueError("The generated benchmark input did not pass inspection.")
    return {f"synthetic-{i:05}": card for i, card in enumerate(result.cards)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=DEFAULT_SIZES)
    scenarios = ("sparse", "crowded", "packed")
    parser.add_argument("--scenarios", nargs="+", choices=scenarios, default=scenarios)
    args = parser.parse_args()
    print("scenario contacts seconds peak_python_mib compared_pairs reports review_notices")
    for scenario in args.scenarios:
        for size in args.sizes:
            cards = fixture(size, scenario)
            tracemalloc.start()
            start = perf_counter()
            report = analyze(cards)
            elapsed = perf_counter() - start
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            print(f"{scenario} {size} {elapsed:.3f} {peak / (1024 * 1024):.2f} "
                  f"{report.compared_pairs} {len(report.pairs)} {len(report.notices)}", flush=True)
            del report, cards


if __name__ == "__main__":
    main()
