from typing import Literal, Optional

from pydantic import BaseModel


class LineItem(BaseModel):
    description: str
    quantity: Optional[float]
    unit: Optional[str]
    unit_price: Optional[float]
    discount: Optional[str]
    currency: Optional[str]
    line_total: Optional[float]


class QuotationExtraction(BaseModel):
    document_type: Literal["quotation", "invoice", "po", "pr", "other"]
    vendor_name: Optional[str]
    quotation_number: Optional[str]
    quotation_date: Optional[str]
    valid_until: Optional[str]
    currency: Optional[str]
    line_items: list[LineItem]
    subtotal: Optional[float]
    tax_rate: Optional[float]
    tax_amount: Optional[float]
    grand_total: Optional[float]
    tax_included: Optional[bool]
    payment_terms: Optional[str]
    delivery_terms: Optional[str]
    warnings: list[str]