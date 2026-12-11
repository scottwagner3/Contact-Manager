"""Measure the local encrypted contact workflow with synthetic contacts only.

Run each tier in its own process for meaningful process high-water RSS.
"""

import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from contact_manager import merge_actions, spreadsheet, spreadsheet_io, vcf
from contact_manager.storage import ImportSetup, Vault
from contact_manager.workspace import Workspace


def synthetic_cards(count):
    cards = []
    for i in range(count):
        # A bounded set of pairs, common phone buckets and binary-photo headers
        # exercise indexing and preservation without any real contact data.
        identity = i - 1 if i % 20 == 1 else i
        phone = f"TEL;TYPE=WORK:+1 202 555 {100 + identity % 100:04}\r\n" if i % 10 == 0 else ""
        photo = "PHOTO;ENCODING=b;TYPE=JPEG:/9j/2Q==\r\n" if i % 100 == 0 else ""
        cards.append((f"BEGIN:VCARD\r\nVERSION:3.0\r\nN:Example {identity};Synthetic;;;\r\n"
                      f"FN:Synthetic Example {identity}\r\nEMAIL:fixture{identity}@example.invalid\r\n"
                      f"NOTE:Synthetic benchmark row {i}\r\nX-SYNTHETIC:Offline fixture\r\n"
                      f"{phone}{photo}END:VCARD\r\n").encode("ascii"))
    return b"".join(cards)


def peak_rss_mib():
    try:
        from resource import RUSAGE_SELF, getrusage
    except ImportError:
        return None
    scale = 1024 * 1024 if sys.platform == "darwin" else 1024
    return round(getrusage(RUSAGE_SELF).ru_maxrss / scale, 2)


def measured(phase, count, action):
    start = perf_counter()
    result = action()
    print(json.dumps({"phase": phase, "contacts": count, "seconds": round(perf_counter() - start, 3),
                      "process_peak_rss_mib": peak_rss_mib()}), flush=True)
    return result


def run(count):
    with TemporaryDirectory(prefix="contact-manager-synthetic-benchmark-") as directory:
        vault = Vault.initialize(Path(directory) / "vault", confirm_key=lambda _: None)
        original = synthetic_cards(count)
        setup = ImportSetup("Synthetic benchmark", "generic", "generic", "cleanup")
        snapshot = measured("verified_archive_and_index", count, lambda: vault.import_bytes("benchmark.vcf", original, setup=setup))
        workspace = Workspace(vault)
        active = measured("open_and_cleanup_scan", count, lambda: workspace.open(snapshot.id))
        if active["contacts"] != count:
            raise ValueError("The verified benchmark count changed.")
        browsed = measured("search_and_first_page", count, lambda: workspace.active.browse({"search": "example"}))
        if browsed["total"] != count:
            raise ValueError("The benchmark search count changed.")
        analysis = measured("duplicate_analysis", count, lambda: merge_actions.analyze(workspace.active.state))
        print(json.dumps({"phase": "duplicate_counters", "contacts": count, "compared_pairs": analysis.compared_pairs,
                          "pairs": len(analysis.pairs), "review_notices": len(analysis.notices)}), flush=True)
        del analysis
        exported = measured("verified_original_version_vcf", count, lambda: vault.export(snapshot.id, selected=None))
        if exported.payload != original:
            raise ValueError("Untouched benchmark export did not preserve the original.")
        del exported
        if count <= spreadsheet_io.MAX_ROWS:
            key = bytes(32)  # Synthetic workbook proof key, used only in this benchmark.
            payload = measured("verified_xlsx", count, lambda: spreadsheet.workbook(key, workspace.active.state))
            planned = measured("unchanged_xlsx_reconciliation", count, lambda: spreadsheet.plan(
                spreadsheet.parse(payload, key), key, workspace.active.state))
            if planned.detail:
                raise ValueError("The unchanged benchmark workbook proposed edits.")
        else:
            print(json.dumps({"phase": "full_xlsx", "contacts": count, "skipped": "exceeds the workbook row limit"}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("count", type=int, choices=(500, 5000, vcf.MAX_RECORDS))
    run(parser.parse_args().count)


if __name__ == "__main__":
    main()
