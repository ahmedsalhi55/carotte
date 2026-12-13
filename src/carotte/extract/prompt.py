"""Prompt for one-page extraction. Bump PROMPT_VERSION on any wording change: it is part
of the cache key, so old answers are never reused for a new prompt."""

from __future__ import annotations

from carotte.schemas.extraction import PROMPT_SCHEMA_VERSION

PROMPT_VERSION = f"p1/{PROMPT_SCHEMA_VERSION}"
MAX_OCR_CHARS = 4000

_SYSTEM_TEMPLATE = """\
You transcribe drill-hole data from ONE scanned page of a historical mineral exploration \
report from Quebec (1930s to today, English or French). {image_instruction} \
The OCR text supplied with it comes from an old automatic OCR and is often wrong inside \
tables: use it only as a hint. The image is the authority.

Rules:
1. Transcribe, never compute or convert. Copy every value exactly as printed, with its \
original units, decimal commas and words such as "Trace", "Nil", "<0.01".
2. Never guess. If a value is present but cannot be read with certainty, set it to null, \
legible=false, and say why in the row's note. Do not fill gaps from neighbouring rows.
3. evidence_text: copy the printed row (or label and value) verbatim, so a reviewer can find it.
4. One output row per printed row. Keep descriptions in their original language.
5. Collar/header fields that are not on this page: value null, evidence_text null, legible true.
6. Gold unit: copy it from the column header into au_unit_raw on every assay row.
7. Depth unit: copy the printed unit (e.g. "Ft.", "(pi)", "m") into depth_unit. If none is \
printed, unit_raw null; set inferred=true only if context makes it clear, and explain in page_notes.
8. If the page has no drill data, return page_kind "other" and empty lists.
"""


def build_user_prompt(doc_id: str, page: int, image_name: str, ocr_text: str) -> str:
    ocr = ocr_text.strip()
    if len(ocr) > MAX_OCR_CHARS:
        ocr = ocr[:MAX_OCR_CHARS] + "\n[... OCR text truncated ...]"
    return (
        f"Report {doc_id}, page {page}.\n"
        f"Page image: ./{image_name}\n\n"
        f"OCR text layer (unreliable, hint only):\n<ocr>\n{ocr}\n</ocr>\n\n"
        "Read the image, then return the structured output."
    )


SYSTEM_PROMPT = _SYSTEM_TEMPLATE.format(
    image_instruction="Open the page image with the Read tool at the path given."
)
# Same rules for backends that receive the image directly (Ollama). The wording of the rules
# is identical, so results from both backends are comparable.
SYSTEM_PROMPT_IMAGE_ATTACHED = _SYSTEM_TEMPLATE.format(image_instruction="The page image is attached.")
