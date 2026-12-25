import csv
import io
import json
from typing import Iterable, List

from fastapi import UploadFile, HTTPException


RESERVED = {"question", "context", "expected_answer"}


def clean_text(value) -> str:
    """JSON null and short CSV rows are empty, not the string "None"."""
    return "" if value is None else str(value).strip()


def _extras(item: dict) -> dict:
    extras = {}
    for key, value in item.items():
        if key is None or key in RESERVED or value is None:
            continue
        text = str(value).strip()
        if text:
            extras[key] = text
    return extras


def clean_rows(items: Iterable[dict]) -> List[dict]:
    """Trim every value and skip rows without a question or context."""
    rows = []
    for item in items:
        question, context = clean_text(item.get("question")), clean_text(item.get("context"))
        if question and context:
            rows.append({
                "question": question,
                "context": context,
                "expected_answer": clean_text(item.get("expected_answer")) or None,
                "extras": _extras(item),
            })
    return rows


def parse_csv_file(content: bytes) -> List[dict]:
    try:
        text = content.decode("utf-8-sig")  # Excel writes a byte-order mark
        if not text.strip():
            raise ValueError("File is empty")
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ValueError("CSV has no headers")
        rows = clean_rows(reader)
        if not rows:
            raise ValueError("No valid rows found (need at least 'question' and 'context' columns)")
        return rows
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid CSV: {e}")


def parse_json_file(content: bytes) -> List[dict]:
    try:
        data = json.loads(content.decode("utf-8-sig"))
        json.dumps(data, ensure_ascii=False).encode()  # Lone surrogates cannot be stored.
        if isinstance(data, dict):
            data = data.get("data", data.get("rows", []))
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise ValueError("JSON must contain a list of objects")
        rows = clean_rows(data)
        if not rows:
            raise ValueError("No valid rows found (need at least 'question' and 'context')")
        return rows
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid JSON: {e}")


async def parse_upload_file(file: UploadFile) -> List[dict]:
    content = await file.read()
    filename = (file.filename or "").lower()
    if filename.endswith(".csv"):
        return parse_csv_file(content)
    elif filename.endswith(".json"):
        return parse_json_file(content)
    else:
        raise HTTPException(status_code=400, detail="File must be .csv or .json")
