"""Authenticated workbook inspection only. Uploads never enter the dialler."""
from io import BytesIO
from zipfile import ZipFile

from .watermelon import scan


def inspect_upload(handler, role, limit):
    if role != "ops_manager":
        return 403, {"error": "Operations manager access required"}
    try:
        size = int(handler.headers.get("Content-Length", "0"))
        if not 0 < size <= limit:
            return 413, {"error": "Check the workbook size"}
        data = handler.rfile.read(size)
        if len(data) != size:
            raise ValueError("Incomplete file")
        with ZipFile(BytesIO(data)) as archive:
            parts = archive.infolist()
            if len(parts) > 1024 or sum(p.file_size for p in parts) > 64 * 1024**2:
                return 413, {"error": "Expanded workbook exceeds the inspection limit"}
            if any(p.filename.lower().endswith("vbaproject.bin") for p in parts):
                return 400, {"error": "Use an XLSX workbook without macros"}
        result = scan(data)
    except Exception:
        return 400, {"error": "Check the XLSX file, INDEX tab and required columns"}
    return 200, result
