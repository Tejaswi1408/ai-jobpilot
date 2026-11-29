import re
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
from xml.sax.saxutils import escape

from docx import Document
from pypdf import PdfReader
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate


def extract(name, data):
    extension = Path(name).suffix.lower()
    if extension == ".pdf" and data.startswith(b"%PDF-"):
        result = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(data)).pages)
    elif extension == ".docx" and data.startswith(b"PK"):
        with ZipFile(BytesIO(data)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 25_000_000:
                raise ValueError("Expanded DOCX is too large")
        document = Document(BytesIO(data))
        result = "\n".join(p.text for p in document.paragraphs)
        for table in document.tables:
            result += "\n" + "\n".join(cell.text for row in table.rows for cell in row.cells)
    else:
        raise ValueError("Upload a valid PDF or DOCX")
    if not result.strip():
        raise ValueError("No text found. Upload a text-based PDF or DOCX")
    return result.strip()[:150_000]


def project_evidence(content):
    sections = {"experience", "professional experience", "work experience", "education",
                "skills", "technical skills", "certifications", "professional summary", "summary"}
    projects = []
    inside = False
    for raw in content.splitlines():
        row = raw.strip().strip(":")
        normalized = row.casefold()
        if normalized in {"projects", "selected projects", "personal projects", "professional projects"}:
            inside = True
        elif normalized in sections or inside and len(row) < 50 and row.isupper():
            inside = False
        elif inside and row:
            projects.append(re.sub(r"^[\s*\-]+", "", row)[:250])
            if len(projects) == 12:
                break
    return projects


def export(content, kind):
    stream = BytesIO()
    if kind == "docx":
        document = Document()
        for line in content.splitlines():
            document.add_paragraph(line)
        document.save(stream)
    else:
        style = getSampleStyleSheet()["Normal"]
        SimpleDocTemplate(stream).build([Paragraph(escape(line) or "&#160;", style)
                                         for line in content.splitlines()])
    return stream.getvalue()
