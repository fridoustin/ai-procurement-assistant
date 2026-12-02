import json
from pathlib import Path

from dotenv import load_dotenv

from pipeline import extract_quotation, make_clients, read_document
from validation import fmt, validate

SAMPLES_DIR = Path("samples")
OUTPUT_DIR = Path("output")
EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}


def process(path: Path, ocr, llm) -> dict:
    markdown_path = OUTPUT_DIR / f"{path.stem}.md"

    # Hasil OCR disimpan supaya menjalankan ulang tidak memanggil (dan menagih) OCR lagi
    if markdown_path.exists():
        markdown = markdown_path.read_text(encoding="utf-8")
    else:
        markdown = read_document(ocr, path)
        markdown_path.write_text(markdown, encoding="utf-8")

    extraction = extract_quotation(llm, markdown)
    report = validate(extraction, markdown)

    result = {
        "file": path.name,
        "extraction": extraction.model_dump(),
        "validation": report,
    }
    json_path = OUTPUT_DIR / f"{path.stem}.json"
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def print_summary(result: dict) -> None:
    extraction = result["extraction"]
    report = result["validation"]
    total = extraction["grand_total"]
    total_text = fmt(total) if total is not None else "-"

    print(f"\n{result['file']}")
    print(f"  vendor : {extraction['vendor_name']}")
    print(f"  total  : {total_text}")
    print(f"  status : {report['status']}")
    for issue in report["issues"]:
        print(f"    [{issue['level']}] {issue['message']}")


def main() -> None:
    load_dotenv()
    OUTPUT_DIR.mkdir(exist_ok=True)

    files = sorted(p for p in SAMPLES_DIR.iterdir() if p.suffix.lower() in EXTENSIONS)
    if not files:
        print(f"Tidak ada file di folder '{SAMPLES_DIR}'.")
        return

    ocr, llm = make_clients()
    for path in files:
        try:
            print_summary(process(path, ocr, llm))
        except Exception as error:  # satu file gagal tidak menghentikan yang lain
            print(f"\n{path.name}\n  GAGAL: {type(error).__name__}: {error}")


if __name__ == "__main__":
    main()