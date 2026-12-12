"""Codena in Chat-Werkzeugen (O-049, E-24).

Der Kern (`core.py`, `render.py`) kennt keine Plattform: Er nimmt Frage und Nutzer an, führt eine gewöhnliche
Chat-Runde aus und liefert Antwort, Quellen, Link in die Webansicht und Nachrichten-ID für Feedback zurück.
Je Plattform übersetzt ein Adapter Ein- und Ausgabe (`teams.py`). Ein weiteres Werkzeug ist ein weiterer
Adapter, nichts Plattformspezifisches im Kern.
"""
