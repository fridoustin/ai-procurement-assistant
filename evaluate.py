import argparse
import json
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv

SAMPLES_DIR = Path("samples")
OUTPUT_DIR = Path("output")
EXPECTED_PATH = SAMPLES_DIR / "expected.json"
NUMBER_TOLERANCE = 0.01


def same(expected, actual) -> bool:
    """Bandingkan nilai: angka dengan toleransi, teks tanpa beda huruf besar/kecil dan spasi."""
    if expected is None or actual is None:
        return expected is None and actual is None
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return abs(expected - actual) <= NUMBER_TOLERANCE
    return " ".join(str(expected).split()).casefold() == " ".join(str(actual).split()).casefold()


def check_file(expected: dict, result: dict) -> list[tuple]:
    """Mengembalikan daftar (field, diharapkan, aktual, lulus)."""
    extraction = result["extraction"]
    report = result["validation"]
    normalized = report["normalized"]

    actual_values = {
        "document_type": extraction["document_type"],
        "vendor_name": extraction["vendor_name"],
        "quotation_number": extraction["quotation_number"],
        "quotation_date_iso": normalized.get("quotation_date_iso"),
        "valid_until_iso": normalized.get("valid_until_iso"),
        "currency": normalized.get("currency"),
        "subtotal": extraction["subtotal"],
        "tax_amount": extraction["tax_amount"],
        "grand_total": extraction["grand_total"],
        "tax_included": extraction["tax_included"],
        "validation_status": report["status"],
    }

    checks = []
    for field, actual in actual_values.items():
        if field in expected:
            checks.append((field, expected[field], actual, same(expected[field], actual)))

    expected_lines = expected.get("line_items")
    if expected_lines is not None:
        actual_lines = extraction["line_items"]
        checks.append(("line_count", len(expected_lines), len(actual_lines),
                       len(expected_lines) == len(actual_lines)))
        for exp_line, act_line in zip(expected_lines, actual_lines):
            for key, value in exp_line.items():
                checks.append((f"line.{key}", value, act_line.get(key), same(value, act_line.get(key))))

    codes_found = {issue["code"] for issue in report["issues"]}
    for code in expected.get("required_issue_codes", []):
        found = code in codes_found
        checks.append(("issue_code", code, "ada" if found else "tidak ada", found))

    return checks


def load_or_run(name: str, use_saved: bool, clients: dict) -> dict:
    saved_path = OUTPUT_DIR / f"{Path(name).stem}.json"
    if use_saved and saved_path.exists():
        return json.loads(saved_path.read_text(encoding="utf-8"))

    # Import di sini supaya mode --saved tidak butuh paket Azure
    from main import process
    from pipeline import make_clients

    if not clients:
        clients["ocr"], clients["llm"] = make_clients()
    return process(SAMPLES_DIR / name, clients["ocr"], clients["llm"])


def percent(passed: int, total: int) -> str:
    return f"{passed / total * 100:.0f}%" if total else "-"


def report(all_checks: dict[str, list[tuple]]) -> dict:
    by_field = defaultdict(lambda: [0, 0])
    total_passed = total_checks = 0

    print("\nHASIL PER FILE")
    for name, checks in all_checks.items():
        passed = sum(1 for c in checks if c[3])
        total_passed += passed
        total_checks += len(checks)
        print(f"  {name:<40} {passed:>2}/{len(checks):<2} {percent(passed, len(checks))}")
        for field, expected, actual, ok in checks:
            by_field[field][1] += 1
            by_field[field][0] += ok
            if not ok:
                print(f"      GAGAL {field}: diharapkan {expected!r}, aktual {actual!r}")

    print("\nAKURASI PER FIELD")
    for field, (passed, total) in sorted(by_field.items()):
        print(f"  {field:<22} {passed:>3}/{total:<3} {percent(passed, total)}")

    print(f"\nTOTAL: {total_passed}/{total_checks} ({percent(total_passed, total_checks)})")
    return {
        "total_passed": total_passed,
        "total_checks": total_checks,
        "by_field": {f: {"passed": p, "total": t} for f, (p, t) in by_field.items()},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluasi akurasi ekstraksi quotation")
    parser.add_argument("--saved", action="store_true",
                        help="pakai hasil di folder output tanpa memanggil model lagi")
    args = parser.parse_args()

    load_dotenv()
    OUTPUT_DIR.mkdir(exist_ok=True)
    expected_all = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))

    clients: dict = {}
    all_checks = {}
    for name, expected in expected_all.items():
        try:
            all_checks[name] = check_file(expected, load_or_run(name, args.saved, clients))
        except Exception as error:
            print(f"{name}: GAGAL DIPROSES ({type(error).__name__}: {error})")

    summary = report(all_checks)
    (OUTPUT_DIR / "evaluation.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()