"""Klartext aus Anhängen und Dateien unbekannten Formats.

Bekannte Formate (PDF, Office, RTF, HTML, text/*) werden mit ihrer Bibliothek gelesen. Andere Dateien wie
fachliche Spezifikationen mit eigener Endung (.spch) kommen oft als application/octet-stream: Ist ihr Inhalt
erkennbar Text, wird er wie Text indiziert; Bilder, Archive und Programme bleiben außen vor.
"""

import io
import os

# Bis zu dieser Größe wird ein Anhang unbekannten Typs geladen, um zu prüfen, ob er Text ist.
SNIFF_MAX_BYTES = 2 * 1024 * 1024
_SNIFF_SAMPLE = 8192

_BINARY_MIME_PREFIXES = ("image/", "audio/", "video/", "font/", "model/")
_BINARY_MIMES = {
    "application/zip",
    "application/x-zip-compressed",
    "application/gzip",
    "application/x-7z-compressed",
    "application/x-rar-compressed",
    "application/x-tar",
    "application/java-archive",
    "application/x-msdownload",
    "application/x-executable",
    "application/vnd.ms-excel",
    "application/vnd.ms-powerpoint",
    "application/vnd.visio",
    "application/vnd.oasis.opendocument.graphics",
}
BINARY_EXTENSIONS = frozenset(
    ".png .jpg .jpeg .gif .bmp .tif .tiff .ico .svgz .webp .heic .mp3 .wav .ogg .mp4 .mov .avi .mkv .wmv "
    ".zip .gz .tgz .7z .rar .tar .bz2 .xz .jar .war .ear .class .exe .dll .so .dylib .bin .iso .img .dmg "
    ".msi .pyc .o .a .lib .obj .db .sqlite .mdb .accdb .pst .ost .xls .ppt .vsd .vsdx .psd .ai .eps .woff "
    ".woff2 .ttf .otf .lnk .tmp".split()
)


def sniff_candidate(mime_type: str | None, filename: str | None) -> bool:
    """Lohnt es, eine Datei unbekannten Typs auf Text zu prüfen? Nein bei erkennbar binären Typen und Endungen."""
    mime = (mime_type or "").split(";")[0].strip().lower()
    if mime.startswith(_BINARY_MIME_PREFIXES) or mime in _BINARY_MIMES:
        return False
    return os.path.splitext(filename or "")[1].lower() not in BINARY_EXTENSIONS


def looks_like_text(data: bytes) -> bool:
    """Text, wenn die Probe keine Nullbytes (außer UTF-16 mit BOM) und kaum Steuerzeichen enthält."""
    sample = data[:_SNIFF_SAMPLE]
    if not sample.strip():
        return False
    if sample.startswith((b"\xff\xfe", b"\xfe\xff")):
        return True
    if b"\x00" in sample:
        return False
    control = sum(1 for byte in sample if byte < 0x20 and byte not in (9, 10, 12, 13, 26, 27))
    return control <= len(sample) // 100


_SUPPORTED_MIME_PREFIXES = ("text/",)
_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_PPTX_MIME = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
_RTF_MIMES = {"application/rtf", "text/rtf"}
_SUPPORTED_MIME_EXACT = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
    _XLSX_MIME,
    _PPTX_MIME,
    *_RTF_MIMES,
}


def _extract_attachment_text(
    data: bytes, mime_type: str, filename: str | None = None
) -> str | None:
    """Klartext eines Anhangs; None, wenn das Format unbekannt und kein Text ist oder nichts enthält."""
    mime = (mime_type or "").split(";")[0].strip().lower()

    if mime == "application/pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(data))
            pages = [page.extract_text() or "" for page in reader.pages]
            return "\n\n".join(p.strip() for p in pages if p.strip()) or None
        except Exception:
            return None

    suffix = {_XLSX_MIME: ".xlsx", _PPTX_MIME: ".pptx", "application/msword": ".doc"}.get(mime)
    if suffix is None and mime in _RTF_MIMES:
        suffix = ".rtf"
    if suffix:
        # Die Bibliotheken lesen Dateien; deshalb über eine Temp-Datei mit passender Endung.
        import os
        import tempfile

        from connectors.folder import _extract_text

        try:
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
                handle.write(data)
                temp_path = handle.name
            try:
                return _extract_text(temp_path).strip() or None
            finally:
                os.unlink(temp_path)
        except Exception:
            return None

    if mime == "text/html":
        from connectors.office import html_to_text

        return html_to_text(data.decode("utf-8", errors="replace")) or None

    if mime == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        try:
            from docx import Document as DocxDoc

            doc = DocxDoc(io.BytesIO(data))
            paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
            return "\n\n".join(paragraphs) or None
        except Exception:
            return None

    if mime.startswith("text/"):
        try:
            from connectors.textio import decode_text

            return decode_text(data).strip() or None
        except Exception:
            return None

    if sniff_candidate(mime, filename) and looks_like_text(data):
        from connectors.textio import decode_text

        return decode_text(data).strip() or None
    return None


def _is_supported_mime(mime_type: str) -> bool:
    mime = (mime_type or "").split(";")[0].strip().lower()
    return mime in _SUPPORTED_MIME_EXACT or any(
        mime.startswith(p) for p in _SUPPORTED_MIME_PREFIXES
    )
