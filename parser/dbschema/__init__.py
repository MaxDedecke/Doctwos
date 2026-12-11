"""Datenbankschema aus DDL, DCLGEN und eingebettetem SQL (Auftrag 11.12.2026, O-043).

``tokens`` zerlegt SQL-Text ohne Zeilenverlust, ``ddl`` liest Tabellen, Sichten, Aliase und Spalten aus
``CREATE``/``ALTER``/``COMMENT``/``LABEL`` und ``DECLARE TABLE`` (DCLGEN), ``dml`` bestimmt, welche Spalten eine
Anweisung liest oder schreibt. Kein Katalogzugriff, kein Raten: Was der Text nicht belegt, bleibt offen.
"""
