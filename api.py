import hmac
import logging
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool

from pipeline import extract_quotation, make_clients, read_document_bytes
from validation import validate

load_dotenv()

API_KEY = os.environ.get("API_KEY")
if not API_KEY:
    raise RuntimeError("Isi API_KEY di file .env sebelum menjalankan API.")

logger = logging.getLogger("quotation-api")

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB

app = FastAPI(
    title="Quotation Extraction API",
    description="Kirim PDF atau gambar quotation, terima JSON hasil ekstraksi dan validasi.",
    version="1.0.0",
)
_clients: dict = {}


def get_clients():
    """Buat klien OCR dan model sekali saja, lalu pakai ulang."""
    if not _clients:
        _clients["ocr"], _clients["llm"] = make_clients()
    return _clients["ocr"], _clients["llm"]


def check_api_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    if not x_api_key or not hmac.compare_digest(x_api_key, API_KEY):
        raise HTTPException(status_code=401, detail="API key tidak valid.")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/api/v1/quotations/extract", dependencies=[Depends(check_api_key)])
async def extract_quotation_endpoint(file: UploadFile = File(...)) -> dict:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Jenis file tidak didukung. Gunakan PDF, JPG, atau PNG.")

    data = await file.read(MAX_FILE_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="File kosong.")
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="Ukuran file melebihi 10 MB.")

    try:
        ocr, llm = get_clients()
        # Panggilan SDK bersifat blocking, jadi dijalankan di thread terpisah
        markdown = await run_in_threadpool(read_document_bytes, ocr, data)
        extraction = await run_in_threadpool(extract_quotation, llm, markdown)
    except Exception:
        logger.exception("Pemrosesan dokumen gagal")
        raise HTTPException(status_code=502, detail="Pemrosesan dokumen gagal. Lihat log server.")

    return {
        "filename": file.filename,
        "extraction": extraction.model_dump(),
        "validation": validate(extraction, markdown),
    }