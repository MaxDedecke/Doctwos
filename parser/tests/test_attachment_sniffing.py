"""Anhänge und Dateien mit fremder Endung (.spch) werden als Text erkannt (DRV-Abgleich S2)."""

import os

from connectors import folder as folder_module
from connectors.attachment_text import looks_like_text, sniff_candidate
from connectors.confluence import _extract_attachment_text, _is_supported_mime

SPCH = "SPEZIFIKATION RV-BEITRAG\n\tFeld BBG-OST  = 7.450,00 €\nRegel: Warnung 235008 bei Überschreitung\n"


def test_octet_stream_text_is_indexed_binary_is_not():
    assert not _is_supported_mime("application/octet-stream")
    assert sniff_candidate("application/octet-stream", "regel.spch")
    text = _extract_attachment_text(SPCH.encode("cp1252"), "application/octet-stream", "regel.spch")
    assert "Warnung 235008" in text and "€" in text
    assert (
        _extract_attachment_text(b"\x89PNG\r\n\x1a\n\x00\x00", "application/octet-stream", "x.spch")
        is None
    )
    assert _extract_attachment_text(SPCH.encode(), "image/png", "bild.png") is None


def test_sniffing_skips_binary_types_and_control_heavy_data():
    assert not sniff_candidate("application/zip", "a.spch")
    assert not sniff_candidate("", "archiv.zip")
    assert looks_like_text(SPCH.encode("utf-16"))
    assert not looks_like_text(bytes(range(1, 32)) * 20)
    assert not looks_like_text(b"   \n")


def test_folder_scan_takes_text_files_with_foreign_extension(tmp_path):
    (tmp_path / "regel.spch").write_text(SPCH, encoding="utf-8")
    (tmp_path / "daten.spch").write_bytes(b"\x00\x01\x02binaer" * 10)
    (tmp_path / "foto.jpg").write_text("kein Bild")
    scan = folder_module._scan_folder(str(tmp_path))
    assert {os.path.basename(p) for p in scan.files} == {"regel.spch"}
    assert "Warnung 235008" in folder_module._extract_text(str(tmp_path / "regel.spch"))
