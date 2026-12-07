import os
from pathlib import Path

from azure.ai.contentunderstanding import ContentUnderstandingClient
from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential

from schemas import QuotationExtraction

SYSTEM_PROMPT = """\
Kamu mengekstrak data dari dokumen pengadaan (hasil OCR dalam format markdown) ke JSON sesuai skema.

Aturan:
- Angka harus bertipe number tanpa simbol mata uang dan tanpa pemisah ribuan.
  Format Indonesia 1.250.000 menjadi 1250000. Format Inggris 1,250,000.00 menjadi 1250000.
- Jika sebuah field tidak ada di dokumen, isi null. Jangan menebak.
- Jangan menghitung ulang. Salin angka persis seperti tertulis, walau tampak salah.
- "subtotal" hanya diisi jika dokumen menulis kata Subtotal. Jika tidak, null.
- "tax_rate" adalah persentase pajak yang tertulis (11 untuk PPN 11%), atau null.
- "tax_amount" hanya jika nilai pajaknya tertulis sebagai angka.
- "tax_included": true jika harga sudah termasuk pajak, false jika belum, null jika tidak disebut.
- "currency" (level dokumen dan tiap baris): tulis persis seperti di dokumen (Rp, USD, IDR). Jika tidak ditulis, null.
- "payment_terms" hanya berisi syarat pembayaran. Catatan pajak masuk ke field pajak.
- "discount" tiap baris: tulis seperti di dokumen (misalnya "10%"), atau null.
- "quotation_date" dan "valid_until": salin teks persis seperti tertulis.
- Nomor dokumen: salin persis. Untuk angka uang, jika huruf O jelas menggantikan angka 0
  karena salah baca OCR, perbaiki dan catat di warnings.
- "vendor_name": hanya nama perusahaan. Jangan sertakan alamat, telepon, email, atau teks lain
  di sekitarnya, walau OCR menggabungkannya dalam satu baris.
- "document_type": quotation, invoice, po, pr, atau other berdasarkan isi dokumen.
- "warnings": hal yang janggal, tidak terbaca, atau tidak konsisten.
"""


def make_clients():
    """Login memakai akun Azure (az login). Tidak ada API key."""
    credential = DefaultAzureCredential()
    ocr = ContentUnderstandingClient(
        endpoint=os.environ["CONTENTUNDERSTANDING_ENDPOINT"],
        credential=credential,
    )
    project = AIProjectClient(
        endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],
        credential=credential,
    )
    return ocr, project.get_openai_client()


def read_document_bytes(ocr: ContentUnderstandingClient, data: bytes) -> str:
    """OCR + tabel dengan prebuilt-layout dari isi file. Mengembalikan markdown."""
    poller = ocr.begin_analyze_binary(
        analyzer_id="prebuilt-layout",
        binary_input=data,
    )
    result = poller.result()
    return "\n\n".join(c.markdown for c in result.contents if c.markdown)


def read_document(ocr: ContentUnderstandingClient, path: Path) -> str:
    """OCR + tabel dengan prebuilt-layout dari sebuah file."""
    return read_document_bytes(ocr, path.read_bytes())


def extract_quotation(llm, markdown: str) -> QuotationExtraction:
    """Kirim markdown ke model, hasilnya dipaksa sesuai skema."""
    response = llm.responses.parse(
        model=os.environ["MODEL_DEPLOYMENT"],
        input=[
            {"type": "message", "role": "system", "content": SYSTEM_PROMPT},
            {"type": "message", "role": "user", "content": f"Dokumen:\n\n{markdown}"},
        ],
        text_format=QuotationExtraction,
        reasoning={"effort": "low"},
    )
    return response.output_parsed