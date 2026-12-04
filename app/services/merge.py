"""Merge separate uploads (e.g. one PDF per module) into a single document.

How a merge works:
  * The documents are combined in the given order into one PDF (images are
    turned into PDF pages first) with poppler's ``pdfunite``, which is already
    installed for page previews, so no extra PDF library is needed.
  * The FIRST document is the master: the merged record takes its document
    type and field values (core and custom). A field left blank on the master
    is filled from the next document that has it, so nothing known is lost.
  * OCR text of every section is combined so search still finds any module.
    No OCR or AI is re-run, so a merge costs nothing.
  * The originals are archived (``merged_into_id`` set, files kept) so the
    merge can be undone, or deleted outright if the caller asks for that.
"""

import logging
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Optional
from uuid import UUID

from fastapi import HTTPException
from PIL import Image
from pdf2image import pdfinfo_from_path
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import POPPLER_PATH
from app.models import Document
from app.services import field_values
from app.services.document_types import document_type_service
from app.services.storage import storage_service

logger = logging.getLogger(__name__)

# Core fields copied from the master (blank ones filled from later documents).
CORE_MERGE_FIELDS = (
    "student_name", "student_id", "course_name", "assignment_name", "grade", "document_date",
)

# "m1", "M 2", "mod3", "module 4", "Module-5" in an assignment name or file name.
_MODULE_RE = re.compile(r"(?<![a-z0-9])m(?:od(?:ule)?)?[\s_-]*(\d{1,2})(?!\d)", re.IGNORECASE)


def active_documents(db: Session):
    """Query of documents that are not archived by a merge."""
    return db.query(Document).filter(Document.merged_into_id.is_(None))


def module_number(document: Document) -> Optional[int]:
    """Module number from the assignment name or file name, if present."""
    for text in (document.assignment_name, Path(document.original_filename or "").stem):
        if text:
            match = _MODULE_RE.search(text)
            if match:
                return int(match.group(1))
    return None


def section_label(document: Document) -> str:
    """Short label for a section of a merged document."""
    if document.assignment_name:
        return document.assignment_name
    number = module_number(document)
    if number is not None:
        return f"Module {number}"
    return Path(document.original_filename or "Document").stem


def page_count(document: Document) -> int:
    """Number of pages in a stored document (images count as one page)."""
    path = storage_service.get_document_path(document.stored_path)
    if not path or path.suffix.lower() != ".pdf":
        return 1
    previews = storage_service.get_preview_paths(document.stored_path)
    if previews:
        return len(previews)
    try:
        return int(pdfinfo_from_path(str(path), poppler_path=POPPLER_PATH).get("Pages", 1))
    except Exception:
        return 1


def _load(db: Session, document_ids: list[UUID]) -> list[Document]:
    """Load documents in the given order; reject missing, archived or repeated ones."""
    if len(set(document_ids)) != len(document_ids):
        raise HTTPException(status_code=400, detail="The same document was selected twice")
    if len(document_ids) < 2:
        raise HTTPException(status_code=400, detail="Select at least two documents to merge")
    found = {d.id: d for d in db.query(Document).filter(Document.id.in_(document_ids)).all()}
    missing = [str(i) for i in document_ids if i not in found]
    if missing:
        raise HTTPException(status_code=404, detail=f"Document not found: {', '.join(missing)}")
    archived = [found[i] for i in document_ids if found[i].merged_into_id]
    if archived:
        raise HTTPException(
            status_code=400,
            detail=f"Already merged into another document: {archived[0].original_filename}",
        )
    return [found[i] for i in document_ids]


def _merged_values(db: Session, documents: list[Document]) -> tuple[dict, dict, dict]:
    """
    Field values for the merged record: the master's, with blanks filled from
    the later documents in order. Returns (core_values, custom_values, sources)
    where sources maps field_key -> index of the document the value came from.
    """
    master = documents[0]
    custom_keys = set(document_type_service.custom_field_map(db, master.document_type))
    core: dict = {}
    custom: dict = {}
    sources: dict = {}
    for index, doc in enumerate(documents):
        for key in CORE_MERGE_FIELDS:
            value = getattr(doc, key)
            if key not in core and value not in (None, ""):
                core[key] = value
                sources[key] = index
        for key, value in field_values.get_values(db, doc.id).items():
            if key in custom_keys and key not in custom and value not in (None, ""):
                custom[key] = value
                sources[key] = index
    return core, custom, sources


def _warnings(documents: list[Document]) -> list[str]:
    """Things worth a second look before merging (not blocking)."""
    warnings = []
    ids = {d.student_id for d in documents if d.student_id}
    if len(ids) > 1:
        warnings.append(f"Different student IDs: {', '.join(sorted(ids))}")
    elif not ids:
        names = {(d.student_name or "").strip().lower() for d in documents if d.student_name}
        if len(names) > 1:
            warnings.append("Different student names and no student ID to confirm they match")
    types = {d.document_type for d in documents}
    if len(types) > 1:
        warnings.append(
            f"Different document types; the merged document will be "
            f"'{documents[0].document_type}' (from the first document)"
        )
    return warnings


def preview_merge(db: Session, document_ids: list[UUID], auto_sort: bool = False) -> dict:
    """
    Describe what a merge would produce without changing anything: the
    sections in page order, the merged record's field values (and which
    document each came from) and any warnings.
    """
    documents = _load(db, document_ids)
    if auto_sort:
        # Stable sort by module number; documents without one keep their place
        # after the numbered ones.
        documents.sort(key=lambda d: (module_number(d) is None, module_number(d) or 0))

    core, custom, sources = _merged_values(db, documents)
    type_config = document_type_service.get_type(db, documents[0].document_type) or {}
    labels = {f["key"]: f.get("label", f["key"]) for f in type_config.get("fields", [])}
    visible = [f["key"] for f in type_config.get("fields", []) if f.get("visible", True)]

    fields = []
    for key in visible:
        value = core.get(key) if key in CORE_MERGE_FIELDS else custom.get(key)
        if hasattr(value, "isoformat"):
            value = value.isoformat()
        fields.append({
            "key": key,
            "label": labels.get(key, key),
            "value": value,
            "from_index": sources.get(key),
        })

    sections = []
    start = 1
    for doc in documents:
        pages = page_count(doc)
        sections.append({
            "document_id": str(doc.id),
            "label": section_label(doc),
            "original_filename": doc.original_filename,
            "student_name": doc.student_name,
            "requires_review": doc.requires_review,
            "start_page": start,
            "page_count": pages,
        })
        start += pages

    return {
        "document_ids": [str(d.id) for d in documents],
        "document_type": documents[0].document_type,
        "sections": sections,
        "total_pages": start - 1,
        "fields": fields,
        "warnings": _warnings(documents),
    }


def _pdfunite() -> str:
    """Path to poppler's pdfunite (POPPLER_PATH first, then PATH)."""
    found = (shutil.which("pdfunite", path=POPPLER_PATH) if POPPLER_PATH else None) or shutil.which("pdfunite")
    if not found:
        raise HTTPException(status_code=500, detail="pdfunite (poppler) not found; cannot merge PDFs")
    return found


def _combine_pdf(documents: list[Document], work_dir: Path) -> Path:
    """Combine the documents' files, in order, into one PDF in work_dir."""
    parts = []
    for index, doc in enumerate(documents):
        path = storage_service.get_document_path(doc.stored_path)
        if not path:
            raise HTTPException(status_code=404, detail=f"Stored file missing for {doc.original_filename}")
        if path.suffix.lower() == ".pdf":
            # Copy to a plain ASCII name: the Windows pdfunite build can't open
            # paths with non-ASCII characters (e.g. an em dash from an
            # extracted course name), and fails with "Couldn't open file".
            part = work_dir / f"part_{index}.pdf"
            shutil.copyfile(path, part)
            parts.append(part)
            continue
        # Image upload: turn it into a one-page PDF first.
        part = work_dir / f"part_{index}.pdf"
        with Image.open(path) as img:
            img.convert("RGB").save(part, "PDF", resolution=150)
        parts.append(part)

    output = work_dir / "merged.pdf"
    result = subprocess.run(
        [_pdfunite(), *[str(p) for p in parts], str(output)],
        capture_output=True, text=True, timeout=300,
    )
    if result.returncode != 0 or not output.exists():
        raise HTTPException(
            status_code=500,
            detail=f"Combining PDFs failed: {(result.stderr or 'unknown error').strip()[:300]}",
        )
    return output


def merge_documents(db: Session, document_ids: list[UUID], delete_originals: bool = False) -> Document:
    """Merge the documents (in this order, first = master) into a new document."""
    # Imported here: the documents router imports this module.
    from app.routers.documents import refresh_review_status, find_and_delete_original_file

    documents = _load(db, document_ids)
    master = documents[0]
    plan = preview_merge(db, document_ids)
    core, custom, _ = _merged_values(db, documents)

    with tempfile.TemporaryDirectory() as tmp:
        combined = _combine_pdf(documents, Path(tmp))
        doc_id, stored_path = storage_service.store_document(combined)

    ocr_parts = [
        f"===== Section {i + 1}: {section_label(d)} ({d.original_filename}) =====\n{d.ocr_text or ''}"
        for i, d in enumerate(documents)
    ]
    sections = [
        {k: s[k] for k in ("document_id", "label", "original_filename", "start_page", "page_count")}
        for s in plan["sections"]
    ]
    master_stem = Path(master.original_filename or "document").stem
    merged = Document(
        id=UUID(str(doc_id)),
        document_type=master.document_type,
        original_filename=f"{master_stem} (merged {len(documents)}).pdf",
        stored_path=str(stored_path),
        ocr_text="\n\n".join(ocr_parts),
        extraction_confidence=master.extraction_confidence,
        ai_used=any(d.ai_used for d in documents),
        ai_input_tokens=sum(d.ai_input_tokens or 0 for d in documents) or None,
        ai_output_tokens=sum(d.ai_output_tokens or 0 for d in documents) or None,
        merge_sections=sections,
        **core,
    )
    db.add(merged)
    db.flush()

    custom_map = document_type_service.custom_field_map(db, merged.document_type)
    for key, value in custom.items():
        field_values.set_value(db, merged.id, key, custom_map[key]["data_type"], value)
    db.flush()

    refresh_review_status(db, merged)
    if merged.requires_review:
        merged.stored_path = storage_service.move_to_review_storage(merged.stored_path)
    else:
        merged.stored_path = storage_service.move_to_final_storage(merged.stored_path)
    merged.stored_path = storage_service.rename_to_descriptive(
        merged.stored_path,
        student_name=merged.student_name,
        course_name=merged.course_name,
        document_type=merged.document_type,
        student_id=merged.student_id,
    )

    now = datetime.utcnow()
    for doc in documents:
        if delete_originals:
            storage_service.delete_document(doc.stored_path)
            find_and_delete_original_file(doc.original_filename)
            field_values.delete_values(db, doc.id)
            db.delete(doc)
        else:
            doc.merged_into_id = merged.id
            doc.archived_at = now

    db.commit()
    db.refresh(merged)
    logger.info(
        "Merged %d documents into %s (%d pages, originals %s)",
        len(documents), merged.id, plan["total_pages"], "deleted" if delete_originals else "archived",
    )
    return merged


def unmerge_document(db: Session, document_id: UUID) -> list[UUID]:
    """Undo a merge: restore the archived originals and delete the merged document."""
    merged = db.query(Document).filter(Document.id == document_id).first()
    if not merged:
        raise HTTPException(status_code=404, detail="Document not found")
    if not merged.merge_sections:
        raise HTTPException(status_code=400, detail="This document is not a merge")
    originals = db.query(Document).filter(Document.merged_into_id == merged.id).all()
    if not originals:
        raise HTTPException(
            status_code=400,
            detail="The original documents were deleted when merging, so this merge can't be undone",
        )
    for doc in originals:
        doc.merged_into_id = None
        doc.archived_at = None
    storage_service.delete_document(merged.stored_path)
    field_values.delete_values(db, merged.id)
    db.delete(merged)
    db.commit()
    logger.info("Undid merge %s; restored %d documents", document_id, len(originals))
    return [d.id for d in originals]


def merge_candidates(db: Session, document: Document) -> list[Document]:
    """
    Other active documents that look like separate uploads for the same
    student: same document type and same student ID (or, when there is no
    ID, the same student name).
    """
    query = active_documents(db).filter(
        Document.id != document.id,
        Document.document_type == document.document_type,
    )
    if document.student_id:
        query = query.filter(Document.student_id == document.student_id)
    elif document.student_name:
        query = query.filter(
            Document.student_id.is_(None),
            func.lower(func.trim(Document.student_name)) == document.student_name.strip().lower(),
        )
    else:
        return []
    return query.order_by(Document.created_at).limit(20).all()
