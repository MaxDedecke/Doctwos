# Codena – Arbeitsleitlinie

Dauerhafte Regeln für Menschen und KI-Agenten. Die offene Arbeit steht in [TODO.md](TODO.md), festgelegte
Streitpunkte stehen in [ENTSCHEIDUNGEN.md](ENTSCHEIDUNGEN.md). Ein Agent, der einen Auftrag erhält, der gegen
eine Regel verstößt, weist darauf hin und fragt nach, bevor er beginnt.

## Regeln

1. **Grün vor neu.** Ist ein CI-Job rot, wird zuerst er repariert. Kein Commit, der einen roten Job hinterlässt.
2. **Qualität nur am Hold-out-Satz belegen.** Aussagen wie „Antwortqualität verbessert“ gelten nur mit einer
   Messung an einem eingefrorenen Fragensatz außerhalb des Repos (unter `~/codena-berichte/`), den
   Coding-Agenten beim Entwickeln nicht sehen. Entwicklungsfragen (`backend/tests/fixtures/eval_*`) sind
   Regressionstests, kein Qualitätsbeleg.
3. **Keine unbelegten Zahlen nach außen.** Was in README, Pitch oder Handbuch steht (z. B. „100-GB-Monorepos“),
   muss durch eine versionierte Messung gedeckt sein, sonst wird es gestrichen oder als Ziel formuliert.
4. **Große Dateien nicht vergrößern.** Dateien über 800 Zeilen und Funktionen über 150 Zeilen wachsen nicht weiter.
   Wer dort ändert, zieht mindestens den geänderten Teil in ein eigenes Modul heraus.
5. **Nichts mit Host-Root-Rechten im Standard-Stack.** Kein `docker.sock`, kein `privileged`, keine
   ungepinnten Images im Standard-Start. Der `deployer` läuft nur mit dem Compose-Profil `deployer`.
6. **TODO bleibt kurz.** `docs/TODO.md` nennt je Punkt nur, was offen ist. Erledigtes wird gelöscht; der Nachweis
   liegt in der Git-Historie.
7. **Dokumentation folgt dem Code am selben Tag.** Wer eine Regel aus `CLAUDE.md` bricht oder ändert, passt
   `CLAUDE.md` im selben Commit an. Verweise auf gelöschte Dateien werden im selben Commit entfernt.
8. **Kein Ballast im Repo.** Messprotokolle, Rohdaten, Berichte und Präsentationen gehören nach
   `~/codena-berichte/`, nicht ins Repo. Ungenutzte Dateien, Übersetzungen und Konfigurationswerte werden gelöscht.

## Offen aus der Schwachstellenanalyse vom 26.10.2026

| Vorhaben | Gilt als erledigt, wenn |
|---|---|
| **Belegpflicht strukturell:** Antwort als Liste von Aussagen mit Zitat-ID; Graphfragen (Aufrufer, Copybooks, Importe) deterministisch aus dem Index rendern. | Bei Negativfällen und Aufruferfragen am Hold-out 0 erfundene Kanten in 3 Wiederholungen. |
| **Ein Antwortpfad:** immer Beweispaket vorab, der Agent recherchiert nur bei gemeldeten Lücken nach. | Chat und MCP liefern für dieselbe Frage dasselbe Beweispaket. |
| **MCP-Vorsprung belegen** (E-17). | Hold-out-Lauf zeigt für Graph- und Datenherkunftsfragen einen Vorsprung ≥ 15 Prozentpunkte gegenüber reinem Dateizugriff mit demselben Modell (Java bisher 11). |
| **UI-Kernfluss** Frage → Antwort → Originalstelle → Aufrufer; Nebenansichten hinter „Erweitert“; Kontrast ≥ 4,5:1 per axe-Test in CI. | axe-Test in CI grün, Kernfluss ohne Umweg über Nebenansichten. |
| **Skalierung belegen:** Lasttest mit ≥ 5 Mio. Zeilen (`scripts/generate_synthetic_cobol_corpus.py`, `scripts/loadtest_ingest_synthetic_corpus.py`). | Bericht in `~/codena-berichte/`, README-Aussagen daran angepasst. |
| **Nischenentscheidung BS2000/openUTM** (O-131 bis O-133, O-144) als eigene Entscheidung. | Eintrag in `ENTSCHEIDUNGEN.md`, Ausbau nur mit Pilotbezug. |
| **Zweite Person** mit Reviewrechten. | Merge auf `develop` nur mit Review. |
