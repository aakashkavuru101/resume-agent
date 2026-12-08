import io
import shutil
import subprocess
import zipfile
from pathlib import Path
from typing import Tuple
from xml.etree import ElementTree

from pypdf import PdfReader

SUPPORTED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024


def detect_languages(text: str) -> list:
    languages = []
    if any("A" <= character <= "Z" or "a" <= character <= "z" for character in text):
        languages.append("English")
    if any("぀" <= character <= "ヿ" or "一" <= character <= "鿿" for character in text):
        languages.append("日本語")
    return languages or ["Unknown"]


class DocumentError(Exception):
    pass


def extract_document(filename: str, content: bytes) -> str:
    if not content:
        raise DocumentError("The document is empty.")
    if len(content) > MAX_DOCUMENT_BYTES:
        raise DocumentError("Documents must be 10 MB or smaller.")
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise DocumentError("Use a PDF, DOCX, TXT, or Markdown resume.")
    try:
        if extension in (".txt", ".md"):
            text = content.decode("utf-8-sig")
        elif extension == ".pdf":
            reader = PdfReader(io.BytesIO(content))
            if reader.is_encrypted:
                raise DocumentError("Password-protected PDFs are not supported; upload an unlocked copy.")
            text = "\n\n".join(page.extract_text() or "" for page in reader.pages)
            if shutil.which("pdftotext"):
                try:
                    result = subprocess.run(["pdftotext", "-layout", "-", "-"], input=content, capture_output=True, timeout=30, check=False)
                    alternative = result.stdout.decode("utf-8", errors="replace").strip()
                    if result.returncode == 0 and len(alternative) > len(text.strip()):
                        text = alternative
                except (OSError, subprocess.TimeoutExpired):
                    pass
        else:
            text = _docx_text(content)
    except DocumentError:
        raise
    except (ValueError, UnicodeError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
        raise DocumentError("The document could not be read. Use a valid, unencrypted file.") from exc
    except Exception as exc:
        raise DocumentError("The document could not be parsed: {}".format(exc)) from exc
    text = text.replace("\x00", "").strip()
    if len(text) < 20:
        raise DocumentError("No usable text was found. For a scanned PDF, use OCR or upload TXT/DOCX instead.")
    return text[:200000]


def _docx_text(content: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        xml = archive.read("word/document.xml")
    root = ElementTree.fromstring(xml)
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs = []
    for paragraph in root.iter(namespace + "p"):
        text = "".join(node.text or "" for node in paragraph.iter(namespace + "t"))
        if text.strip():
            paragraphs.append(text)
    return "\n\n".join(paragraphs)


def folder_resume(folder: Path) -> Tuple[str, str, Path]:
    preferred = [folder / ("resume" + extension) for extension in (".pdf", ".docx", ".txt", ".md")]
    candidates = [path for path in preferred if path.is_file()]
    if not candidates:
        candidates = [path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS] if folder.exists() else []
    if not candidates:
        raise DocumentError("Place resume.pdf, resume.docx, resume.txt, or resume.md in {}.".format(folder))
    if len(candidates) > 1:
        raise DocumentError("Multiple resumes found in {}. Keep only one or name the intended file resume.<ext>.".format(folder))
    path = candidates[0]
    if path.stat().st_size > MAX_DOCUMENT_BYTES:
        raise DocumentError("Documents must be 10 MB or smaller.")
    return path.name, extract_document(path.name, path.read_bytes()), path
