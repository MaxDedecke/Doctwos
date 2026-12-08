# Erkenntnisse und Änderungspakete

Fachlich geprüftes Wissen über den Bestand: Erkenntnisse mit Belegen, ihre Versionsbindung an Commits, Änderungspakete mit Git-Diff und CI-Ergebnissen, ihre Nutzung in Web, Chat und MCP sowie die Pflege im Team. Die CI-Einrichtung steht in `docs/DEPLOYMENT.md`, Abschnitt 17.

1. Entwicklungsablauf mit Erkenntnissen und Änderungspaketen (07.11.2026)
2. Versionsgebundene Erkenntnisse und Commit-Prüfung (07.11.2026)
3. Automatische CI-Anbindung (07.11.2026)
4. Durchgängige Projektbelege in Web, Chat und MCP (08.11.2026)
5. Pflege vieler Erkenntnisse im Team (08.11.2026)
6. Arbeitsablauf im Team

## 1. Entwicklungsablauf mit Erkenntnissen und Änderungspaketen (07.11.2026)

Das Änderungspaket ergänzt Erkenntnisse, deren Codeobjekt oder Datei als Beleg zu
einem betroffenen Objekt passt. Alle Prüfstatus werden angezeigt. Nur freigegebene,
aktuelle Erkenntnisse gelangen in das Chat-Retrieval. Die Suche berücksichtigt
zusätzlich Codeobjekte, die in der Frage genannt werden, und ihre Belegzuordnung.

Die Prüfansicht kann eine Erkenntnis überarbeiten, verwerfen oder nach einer
Quellenänderung erneut freigeben. Überarbeiten erzeugt einen Entwurf am selben
Eintrag. Frühere Aussage, Belege, Prüfer und Prüfzeit bleiben in der Historie.
Projekt-Admins brauchen für die Freigabe einen anderen Autor, globale Admins
behalten ihre bisherige Ausnahme. Die API prüft die angezeigte Revision und
serialisiert gleichzeitige Entscheidungen. Neu gespeicherte Dateibelege erhalten
einen Fingerprint aus den indizierten Chunks. Ein unveränderter Fingerprint
verhindert die Veraltungsmarkierung bei Änderungen anderer Dateien. Bei älteren
Belegen ohne Fingerprint bleibt die konservative Quellenprüfung wirksam.

Git-Diffs ordnen geänderte Head-Zeilen den kleinsten überlappenden Routinen zu.
Deklarationen außerhalb einer Routine verwenden das kleinste überlappende
Codeobjekt. Reine Löschungen werden mit ihrem Head-Anker ausgewiesen. Ihre
historischen Aufrufer erfordern einen Index der früheren Revision.
Die vorhandenen Grenzen und Kürzungshinweise gelten weiter.

Optional lässt sich im Änderungspaket eine JSON-Datei mit Build-Belegen auswählen.
Die gleichen Query-Parameter können mit einem POST an
`/projects/{project_id}/change-package` und diesem JSON-Body verwendet werden.

```json
{
  "source_id": 8,
  "commit": "0123456789012345678901234567890123456789",
  "effective_pom": "<project><groupId>example</groupId><artifactId>app</artifactId><version>1</version></project>",
  "dependency_tree": {
    "groupId": "example",
    "artifactId": "app",
    "version": "1",
    "children": []
  },
  "active_profiles": ["integration"],
  "junit_xml": "<testsuite><testcase name=\"createsOwner\"/></testsuite>"
}
```

Das effektive POM stammt aus dem Maven-Build, der Dependency-Tree aus dem
JSON-Ausgabeformat von `dependency:tree`, der Testbericht aus Surefire/Failsafe.
Für Reaktoren kann das effektive POM einen `projects`-Wurzelknoten enthalten.
Die JSON-Datei bündelt die Textinhalte dieser Artefakte. Quell-ID und vollständiger
Commit müssen zu einer abgeschlossenen indizierten Quelle des Pakets passen.
Die Angaben werden als vom Aufrufer gelieferte Build-Belege angezeigt.
Codena führt beim Import keine Maven-Plugins aus. Die Artefakte werden je Abfrage
ausgewertet und verändern weder den statischen Graphen noch das Parser-Profil.

Migrationen `0044_insight_revisions`, `0045_unresolved_reference_index` und gemeinsames Modellpaket 1.7.1 werden für
Backend und Parser benötigt. Die Migration erfolgt über den vorhandenen
Backend-Startablauf. Nach einem Update müssen beide Images neu gebaut werden.

Lokale Prüfung am 07.11.2026 nach Umsetzung ergab 893 bestandene Backend-Tests
(1 Skip), 854 Parser-Tests (7 Skips) und 1.100 Frontend-Tests. TypeScript, ESLint
für die geänderten Oberflächen, Ruff und die Formatprüfung bestanden.
Backend, Frontend, Parser-, Link- und Beat-Worker wurden neu gebaut beziehungsweise
mit dem gemeinsamen neuen Image gestartet. Migration 0044 ist angewendet, alle
acht Container melden healthy. Die lesende Live-Prüfung liefert Erkenntnis 10
(outdated) im Syncope-Paket und acht geänderte Objekte aus vier Dateien im
Petclinic-Diff 0d064b0 → 500158f. Vor Migration 0045 war die Suche nach ungelösten Zielnamen
im Syncope-Graphen langsam; ein Lauf dauerte 25,9 Sekunden. Petclinic
benötigte 2,2 Sekunden. Diese Einzelläufe belegen keinen allgemeinen Durchsatz.


Die Nachmessung nach Migration 0045 verwendet denselben Syncope-Startpunkt
(CodeEntity 81904, incoming, 1 Hop, 20 Knoten). Das vollständige Paket benötigt
in drei lokalen Läufen 209, 76 und 73 ms. Es liefert weiterhin vier Codeobjekte
und Erkenntnis 10 mit Status outdated. Die SQL-Teilabfrage benötigte vor der
Migration 11.308 ms und filterte 3.531.143 Kanten. Mit dem partiellen Index
`ix_code_edges_unresolved_project_name` benötigt sie 0,106 ms Ausführungszeit.
Der Index umfasst im gemessenen Bestand 102 MB. Diese lokalen Läufe sind
keine Durchsatz- oder Kaltstartgarantie.

Migration 0045 baut den Index auf Projekt, lower(dst_name) und ID für ungelöste
oder dynamische Kanten ohne Zielobjekt nebenläufig auf. Ein unterbrochener
Indexaufbau wird beim nächsten Versuch durch Entfernen des ungültigen Index
und erneuten Aufbau repariert. Die Filter und Auflösungsstatus der fachlichen
Abfrage bleiben erhalten. Die Git-Diff-Auswertung liegt in `services/change_diff.py`,
damit das bestehende große Änderungspaket-Modul durch die Erweiterung schrumpft.

Vor dem Commit der Performancekorrektur bestanden 895 Backend-Tests (2 Skips),
854 Parser-Tests (7 Skips) und 1.100 Frontend-Tests. TypeScript, Ruff,
Formatprüfung und Design-Token-Prüfung bestanden. ESLint meldete keine Fehler
und zehn bestehende Warnungen. Migration 0045 wurde zusätzlich mit vorhandenem
Index wiederholt sowie auf einer isolierten Testdatenbank zurück- und wieder
vorwärts migriert. Regressionen prüfen die gemeinsame Indexdefinition und
unveränderte ungelöste/dynamische Namensauflösung für Java und COBOL.

Commitvergleich im Chat (09.11.2026): Das Änderungspaket nennt geänderte Dateien und Zeilenbereiche, der Agent
konnte Dateien aber nur im Zielstand lesen; ein Vorher/Nachher-Vergleich war nicht belegbar (Katalogtest J11).
Das Agentenwerkzeug `view_commit_diff` (`backend/services/commit_diff.py`) liefert die begrenzten Diff-Abschnitte
zwischen zwei Revisionen der Git-Quelle mit entfernten und hinzugefügten Zeilen und der umgebenden Methode aus dem
Hunk-Kopf (Git-Diff-Treiber für Java, Python, CSS, HTML; eigenes Muster für COBOL-Paragraphen und -Sections, ohne
das Repository zu verändern). Zeilen des Zielstands zählen als gelesene Quellen und sind zitierbar.

## 2. Versionsgebundene Erkenntnisse und Commit-Prüfung (07.11.2026)

Jede neue Erkenntnis hält die Quellenstände ihrer Belege fest. Bei Git gehören
Quell-ID, Repository-Identität, konfigurierter Branch, vollständiger Commit und
Analysekontext dazu. Der Analysekontext umfasst Quellkonfiguration und die
Analyse-Fingerprints der belegten Dateien. Ist kein Branch konfiguriert, bleibt
die Bindung ausdrücklich commitbezogen. Eine Freigabe übernimmt diesen Stand
erst nach Vergleich mit den vom Client angezeigten Versionsangaben.

Historische Erkenntnisse erhalten durch Migration 0046 keine nachträglich
geratene Versionsbindung. In Projekten mit Git-Quellen werden sie bis zur
erneuten Prüfung aus dem automatischen Chat-Kontext ausgeschlossen.
Projektwissen in Projekten ohne Git-Quellen behält seinen bisherigen Ablauf.
Alte Belege mit Objekt-ID oder eindeutigem Dateipfad können bei ausdrücklicher
Freigabe dem aktuellen Quellenstand zugeordnet werden. Mehrdeutige oder fehlende
Belege bleiben ungeklärt.

Das Retrieval prüft Commit, Branch, Repository und Analysekontext. Bei einem
gewählten Git-Kontext werden Erkenntnisse anderer Git-Quellen ausgeschlossen.
Ein neuer Commit sowie ein neuer Analysekontext können auch bei unveränderter
Belegdatei eine erneute Prüfung erfordern. Freigegebene abgeleitete Erkenntnisse
verfolgen zusätzlich die Revisionen ihrer referenzierten Erkenntnisse. Zyklen
und mehr als vier Verweisebenen verhindern die Freigabe.

Die bestehende Ansicht „Erkenntnisse prüfen“ enthält die Commit-Prüfung.
Git-Quelle und neue Referenz auswählen und „Commit prüfen“ ausführen.
Die Referenz wird gegen lokal verfügbare Git-Objekte auf einen vollständigen
Commit aufgelöst. Pro Seite werden bis zu 25 Erkenntnisse untersucht.
Der Bericht zeigt die Aussage, den Prüfstatus, Ausgangs- und Zielcommit sowie
geänderte Belege und erfasste Abhängigkeitsdateien. Für bis zu drei geänderte
Dateien erscheinen begrenzte Diff-Vorschauen. Weitere Seiten sind nachladbar.

Die Prüfung unterscheidet geänderte Belege/Abhängigkeiten, unveränderte
Belegdateien und nicht prüfbare Fälle. Sie verändert keine Erkenntnis und
erteilt keine fachliche Freigabe. Ein Zielcommit kann vor seiner Indizierung
untersucht werden. Freigeben ist erst für den vollständig indizierten Zielstand
möglich. Dabei gelten weiterhin Vier-Augen-Regel, Admin-Ausnahme,
Revisionsprüfung und Quellenversionsprüfung. Die Historie erhält die bisherige
Aussage einschließlich ihrer Versionsbindung.

Die erfassten Abhängigkeitsdateien stammen aus aufgelösten direkten
Codebeziehungen im selben Repository zum Zeitpunkt der Bindung. Bis zu 100
solche Pfade werden gespeichert. Dynamische Beziehungen, weitere Repositories
und beliebige Laufzeiteffekte sind zusätzliche fachliche Prüffragen.
„Belegdateien unverändert“ bezeichnet den Dateivergleich und bestätigt keine
semantische Gültigkeit. Fehlende lokale Revisionen, fehlende Dateien und
überschrittene Grenzen erscheinen als nicht prüfbar.

Die lesenden APIs sind
`GET /projects/{project_id}/insights/commit-sources` und
`GET /projects/{project_id}/insights/commit-check` mit `source_id`,
`target_ref`, optional `after_id` und `limit`.
Die Freigabe übermittelt neben `expected_revision` die angezeigten
`expected_versions`. Die APIs prüfen vor Zugriff die Projektberechtigung.
Migration 0046 und gemeinsames Modellpaket 1.8.0 werden von Backend und Parser
benötigt.

Die Abnahme dieses Auftrags umfasst 903 bestandene Backend-Tests (1 Skip),
854 Parser-Tests (7 Skips) und 1.104 Frontend-Tests. Echte temporäre Git-Repositories
prüfen geänderte Abhängigkeiten, gelöschte Belege, Profilwechsel beim selben
Commit, Main-/Release-Isolation, ungebundene Altbestände, seitenweise Abfragen,
explizite Freigabe mit Versionskonflikt und die Weitergabe über Erkenntnisreferenzen.
Java und COBOL verwenden denselben Vergleich. Ein leerer neuer Commit erfordert
ebenfalls die ausdrückliche Freigabe seiner neuen Versionsbindung.
Die Frontend-Tests prüfen außerdem verspätete Antworten nach Wechsel des
Zielcommits, unindizierte Ziele und die Vier-Augen-Regel. TypeScript, Ruff,
Formatprüfung, ESLint und Design-Token-Prüfung bestanden. Migration 0046 wurde
auf einer isolierten Datenbank vorwärts und rückwärts geprüft.

## 3. Automatische CI-Anbindung (07.11.2026)

Das Änderungspaket übernimmt jetzt gespeicherte CI-Ergebnisse automatisch für
den jeweiligen vollständig indizierten Commit. Die einmalige Einrichtung
erfolgt unter „CI-Anbindung verwalten“. Runner, GitHub Action, GitLab-Beispiel,
Berechtigungsmodell und Grenzen sind in `docs/DEPLOYMENT.md`, Abschnitt 17, beschrieben.

Regressionen in `backend/tests/test_ci_builds.py` prüfen frühe Uploads vor dem
Sync, exakte Commit-Zuordnung, Wiederholung und Konflikt, parallele identische
Uploads, verspätete frühere Versuche, Tokenablauf/Widerruf, deaktivierte Nutzer,
Projektrollen und Quellenänderungen. Ein End-to-End-Test führt den echten
Python-Runner mit simuliertem Maven gegen die HTTP-API aus. Er prüft mehrere
Module, Surefire/Failsafe, Entfernung alter Reports, bereinigte POM-Daten und
den unveränderten Fehlercode eines fehlgeschlagenen Maven-Laufs.
Die Oberflächentests prüfen Tokenausgabe, Ausblenden des Secrets, Rollen sowie
die getrennte Anzeige von Build- und Teststatus.

## 4. Durchgängige Projektbelege in Web, Chat und MCP (08.11.2026)

Das Änderungspaket liefert Erkenntnisse jetzt mit `version_state` und
`usable_as_knowledge`. Die kompakte Agentenausgabe erhält sowohl Erkenntnisse
als auch commitgebundene CI-Läufe, statt diese Felder zu verlieren.
Allgemeine Recherche verwendet nur aktuelle Freigaben. Im Änderungspaket bleiben
alle Prüfstatus sichtbar; Entwürfe, verworfene und veraltete Erkenntnisse dürfen
nicht als freigegebene Aussagen behandelt werden.

`answer_context` enthält zusätzlich relevante Erkenntnisse und CI-Ergebnisse
für die ermittelten Quellen. Fragen nach CI/Builds ohne Symbol können die ersten
20 Git-Quellen des Projekts berücksichtigen; eine Kürzung wird ausgewiesen.
Die Wissenssuche des internen Chat-Agenten und MCP-`search_knowledge` liefern
dieselben Ergänzungen. Fehlende/ausgefallene Embeddings verhindern beim
MCP-Wissenszugang nicht den lexikalischen Rückfall und die Projektbelege.

MCP-`inspect_change_package` nimmt `project_id`, ein `entity_id`/`file_path`
oder `base_ref` und `head_ref`, optional `source_id`, sowie die bestehenden
Richtungs-/Hop-/Mengenparameter an. Es nutzt dieselbe HTTP-Eingabeprüfung und
Projektberechtigung. Das Werkzeug liest ausschließlich; ein MCP-Token erhält
keine CI-Upload- oder Freigaberechte.

Projektbelege tragen `[Insight:id]` bzw. `[CI:id]` als Zitiermarker.
Chat-SSE und Nachrichtenhistorie enthalten nur tatsächlich zitierte
Erkenntnis-/CI-Snapshots. CI-Quellen öffnen die gemeinsame Ergebnisansicht mit
Commit, Job, Variante, Buildstatus und unabhängigem Teststatus. Historische
Antworten behalten ihren gespeicherten Stand; sie werden nicht nachträglich
auf den neuesten Build umgeschrieben. Beim Ableiten einer weiteren Erkenntnis
bleiben Erkenntnisreferenzen und CI-Lauf-ID mit Quellbezug erhalten.
Anlegen und Freigeben prüfen CI-Belege gegen deren tatsächliche Quelle und
den aktuellen Commit. Ein historischer Chat-Build lässt sich dadurch nicht
als Beleg eines neueren Quellenstands freigeben.

Kompakte Ausgaben zeigen höchstens fünf Erkenntnisse und fünf CI-Läufe.
CI-Details enthalten bis zu zwei Module, vier Dependencies und zwei Testreports
pro Modul; Status, Zähler und Sammlungshinweise bleiben getrennt. Weitere
Kürzungen durch das Zeichenbudget sind explizit. Das Agenten-Änderungspaket
bleibt gültiges JSON unter 8.000 Zeichen; `answer_context` berücksichtigt sein
gewähltes Gesamtbudget. Das XML-escaped Projektbeleg-Promptsegment bleibt
unter 8.000 Zeichen. Kompakte Ergebnisse ersetzen nicht die Detailansicht oder
die Originalpipeline und treffen keine Aussage über vollständige Testabdeckung.

`backend/tests/fixtures/project_evidence_cases.json` enthält je einen
Java- und COBOL-Fall. `test_project_evidence.py` prüft HTTP-Webpaket,
Agentenprojektion, Antwortkontext, lokale Wissenssuche und MCP-Wissenssuche,
MCP-Protokollregistrierung/-Aufruf, Projektisolation, falsche Commit-/Repository-/
Quellenstände, unvollständige Indizes, ältere aktuelle Erkenntnisse hinter
veralteten Kandidaten, gültiges begrenztes JSON sowie Chat-SSE/Persistenz in
Agenten- und Standard-RAG-Betrieb. Modellantworten und Embeddings werden dabei
simuliert; diese Regressionen sind kein neuer Beleg fachlicher LLM-Qualität.

Die Abschlussprüfung dieses Stands bestand mit 943 Backend-Tests (1 Skip),
854 Parser-Tests (7 Skips) und 1.110 Frontend-Tests. TypeScript, ESLint ohne
Fehler, Design-Token-Prüfung sowie Ruff/Lint und Formatprüfung bestanden.
31 neue Backendfälle prüfen die durchgängigen Projektbelege. Für den Parserlauf
werden die vorhandenen Prüfskripte unter `/scripts` in den isolierten
Testcontainer eingebunden. Es wurden keine Datenbankmodelle oder Abhängigkeiten
geändert; Migration 0047 bleibt der aktuelle Stand.

## 5. Pflege vieler Erkenntnisse im Team (08.11.2026)

Die bisher vollständig geladene Prüfliste wurde durch serverseitige Suche,
Aufgabenfilter und Seiten ersetzt. Zuständigkeiten, persönliche Hinweise,
Belegpflege und ausdrücklich bestätigte Sammelfreigaben beschreibt
Abschnitt 6. Die Versionsbindung bleibt streng;
auch unveränderte Belegdateien erteilen keine automatische Freigabe.

Die Relevanzauswahl nutzt PostgreSQL-Text-Ranking und vorhandene,
profilgebundene Embeddings zusätzlich zu konkreten Belegbeziehungen.
Das betrifft den gemeinsamen Erkenntniskontext von Chat und MCP. Ein
automatisierter Synonymfall prüft die Auswahl bei unterschiedlicher Wortwahl,
die anschließende Commit-Prüfung schließt veraltetes Wissen weiterhin aus.
Diese Regression ersetzt keine fachliche Qualitätsmessung am Hold-out.

Das gemeinsame Modellpaket ist 1.10.0, die Migration ist 0048.
Backend und Parser müssen gemeinsam aktualisiert werden. Beispiele und
Grenzen stehen in Abschnitt 6.

## 6. Arbeitsablauf im Team

### 6.1 Arbeitsablauf

Die Ansicht „Erkenntnisse prüfen“ zeigt standardmäßig offene Prüfaufgaben.
Die Liste lädt 25 Einträge pro Seite. Suche, Status, eigene Verantwortung,
zugewiesene Prüfungen und unzugewiesene Aufgaben werden auf dem Server gefiltert.
Ohne Suchtext stehen überfällige Termine zuerst, danach Priorität,
Prüfstatus, Termin und Alter. Mit Suchtext hat die Textrelevanz Vorrang.
Die Statuszähler beziehen sich auf das ganze Projekt, die Trefferzahl auf die
aktuell gesetzten Filter.

Neue Entwürfe erhalten ihren Autor als Verantwortlichen. Bestehende Erkenntnisse
bleiben unzugewiesen, bis ein Projekt-Admin eine Zuständigkeit festlegt.
Admins können Verantwortlichen, Prüfer, Priorität und Prüftermin ändern.
Verantwortliche dürfen die Aussage und ihre Belege überarbeiten und eine
Prüfung bei einem aktiven Projekt-Admin anfordern. Diese Zuweisung erteilt keine
neuen Freigaberechte. Die Vier-Augen-Regel und die bestehende Ausnahme für
globale Admins bleiben erhalten.

„Details öffnen“ lädt Aussage, Quellenstände, Belege und die letzten 20
Historieneinträge. Beim Überarbeiten werden Codeobjekte, Dateien, andere
Erkenntnisse und CI-Läufe im Projekt gesucht und einzeln hinzugefügt oder
entfernt. Dateibelege besitzen bearbeitbare Zeilenbereiche. Der Server prüft
Projektzugehörigkeit, Fundstellen, Zeilen und CI-Commit. Auch ältere Dokumentchunks
ohne direkte Projekt-ID werden über ihre projektgebundene Quelle geprüft.
Fingerprints stammen aus dem Index; vom Client mitgebrachte Fingerprints werden
nicht als aktuelle Belege übernommen. Alte Aussagen, Belege und Freigaben bleiben
in der Historie erhalten.

Ein überarbeiteter Eintrag wird zum Entwurf. Ist eine referenzierte Erkenntnis
geändert worden, werden freigegebene abhängige Erkenntnisse ebenfalls zur
Prüfung vorgelegt. Reine Zuständigkeitsänderungen verwenden eine eigene
`work_revision` und invalidieren keine fachlichen Erkenntnisreferenzen.

### 6.2 Persönliche Hinweise

„Meine Hinweise“ ist in der Sidebar und in der Prüfansicht für das ausgewählte
Projekt verfügbar. Hinweise entstehen bei Zuweisung, angeforderter Prüfung,
Quellenänderung, Änderung einer referenzierten Erkenntnis sowie Freigabe/Verwerfen.
Bei Quellenänderungen werden Verantwortlicher und ausgewählter oder bisheriger
Prüfer benachrichtigt. Der Handelnde erhält keinen Hinweis auf seine eigene Aktion.

Die Hinweise werden innerhalb derselben Datenbanktransaktion wie die Änderung
gespeichert. Pro Empfänger, Ereignis und Änderungszyklus wird dedupliziert.
Eine bereits veraltete Erkenntnis erzeugt nicht bei jedem weiteren Commit einen
neuen Hinweis. Beim Freigeben oder Verwerfen werden die bisherigen Aufgabenhinweise
geschlossen. Neue Ereignisse bleiben separat erkennbar.

Das Öffnen eines Hinweises markiert genau diesen als gelesen; „Hinweise als gelesen
markieren“ bestätigt alle eigenen Hinweise dieses Projekts. Die Inbox lädt bis
zu 25 Hinweise und zeigt weitere offene Einträge durch Zähler/Kürzungshinweis.
Bei sichtbarer Anwendung wird einmal pro Minute nachgeladen. Projekt- und
Teamrechte werden bei jedem Abruf erneut geprüft; Antworten sind nicht cachebar.
Es gibt keine externe E-Mail-/Messenger-Zustellung.

### 6.3 Mehrere geprüfte Erkenntnisse freigeben

Nach dem Öffnen eines freigabefähigen Eintrags lässt er sich für die gemeinsame
Freigabe auswählen. Höchstens 20 Einträge bilden eine Auswahl.
Die ausdrückliche Bestätigung bezieht sich auf jede ausgewählte Aussage und
ihren angezeigten Quellenstand. Der Server prüft pro Eintrag erneut Revision,
Quellenversionen, vollständig indizierten Stand und Vier-Augen-Regel.

Das Ergebnis enthält Erfolg beziehungsweise Konflikt je Eintrag.
Es handelt sich um einzelne Freigaben, nicht um eine atomare Gesamttransaktion.
Eine neue Version wird niemals allein deshalb freigegeben, weil ihre Belegdateien
unverändert sind. Bei zwischenzeitlicher Änderung sind Aktualisierung und erneute
Prüfung erforderlich.

### 6.4 Relevanz und Begrenzung

Die Textsuche nutzt einen PostgreSQL-GIN-Index und `ts_rank_cd`.
Im Chat-/MCP-Kontext werden Texttreffer und semantische Treffer per
Rangfusion kombiniert; konkrete Belegbeziehungen bleiben ein zusätzlicher Zugang.
Nur freigegebene, aktuelle Erkenntnisse mit passender Quellenbindung gelangen in
den Antwortkontext.

Der vorhandene Parser-Worker aktualisiert alle zwei Minuten bis zu 25 fehlende
oder veraltete Erkenntnis-Embeddings. Unveränderte Texte werden bei erneuter
Freigabe nicht neu eingebettet. Profilidentität und vollständiger Text-Hash
verhindern die Nutzung von Vektoren für andere Texte oder Modellkonfigurationen.
Der Vektor bezieht sich auf höchstens 4.000 UTF-8-Bytes von Titel und Aussage;
das Datenmodell bleibt bei 1.024 Dimensionen. Ein HNSW-Index unterstützt die
begrenzte Kandidatensuche. Eine ungefähre semantische Suche ist kein Anspruch
auf vollständige Treffer.

Fehlt ein passendes Profil oder ist der Embedding-Endpunkt nicht erreichbar,
bleiben indizierte Textsuche und Belegbeziehungen nutzbar. Zusätzliche
Query-Embeddings sind auf drei Sekunden begrenzt; der Standard-Chat verwendet
seinen bereits erzeugten Query-Vektor bei übereinstimmender Konfiguration erneut.
Die Rangfusion arbeitet mit bis zu 40 Kandidaten pro Suchkanal.
Versionsprüfung und Belegbudget gelten danach weiterhin.

Diese Regeln sind technisch regressionsgeprüft. Ein Qualitätsvorsprung der
Modellantworten oder ein bestimmter Teamdurchsatz ist damit nicht zugesichert.

### 6.5 API und Betrieb

- `GET /projects/{id}/insight-worklist`: Suche, Filter, Priorität,
  `limit` 1–50, `offset` 0–100.000, Trefferzahl und Statuszähler.
- `GET /projects/{id}/insight-assignees`: aktive Projektmitglieder,
  Freigabefähigkeit und eigene Verwaltungsberechtigung; bis zu 500 Kandidaten.
- `GET /projects/{id}/insights/{insight_id}`: Detail mit begrenzter Historienanzeige.
- `PATCH /projects/{id}/insights/{insight_id}/assignment`:
  `expected_revision`, `expected_work_revision` und zu ändernde Zuständigkeiten.
- `POST /projects/{id}/insights/{insight_id}/review`: zusätzlich optional `evidence`;
  beim Überarbeiten mindestens ein und höchstens 50 Belege, Aussage bis 32.000 Zeichen.
- `GET /projects/{id}/insight-evidence-options`: begrenzte Auswahl im Projekt.
- `GET /projects/{id}/insight-notifications` und zugehörige `POST .../read`-Routen:
  persönliche Inbox und Lesebestätigung.
- `POST /projects/{id}/insight-batch-approval`: ausdrückliche Sammelfreigabe.
- Die bisherige `GET .../insights`-Array-API bleibt erhalten, lädt aber höchstens
  100 Einträge; `offset` erlaubt bestehenden Clients weitere Seiten.

Migration `0048_insight_team_workflow` und Modellpaket `1.10.0` benötigen ein
gemeinsames Update von Backend und Parser. Die PostgreSQL-spezifischen
Text-/JSON-Indizes sind für kleine SQLite-Parserfixtures konditional.
Der vorhandene Beat und Parser-Worker führen die Embedding-Pflege aus; neue
Dienste, Bibliotheken und Datenübertragungen an externe Benachrichtigungsdienste
werden dafür nicht benötigt.

Neue Regressionen stehen in `backend/tests/test_insight_maintenance.py`,
`parser/tests/test_insight_embeddings.py` und den Komponentenprüfungen der
Prüfliste, Belegbearbeitung und Inbox. Datenbankmigrationen sind auf einer
isolierten Datenbank vorwärts/rückwärts/vorwärts geprüft.

### 6.6 Nachweis für diesen Stand

Die Abschlussprüfung bestand mit 954 Backend-Tests (1 Skip), 857 Parser-Tests
(7 Skips) und 1.116 Frontend-Tests. TypeScript, ESLint ohne Fehler,
Design-Token-Prüfung, Ruff und Formatprüfung bestanden.
Die Worklist-Prüfung legt 10.000 Erkenntnisse in einer isolierten Datenbank an
und prüft Reihenfolge, Filter, getrennte Seiten und begrenzte Antworten.
Dies ist ein funktionaler Skalierungsnachweis, keine Mehrbenutzer-Latenzzusage.

Die Tests prüfen außerdem persönliche Lesebestätigungen und Rollen,
Belegüberarbeitung einschließlich Dokumentchunks über Quellenzugehörigkeit,
Quellenänderungen, Projektwissen nach Hinzufügen einer Git-Quelle,
referenzierte Erkenntnisse, Sammelfreigabekonflikte,
profil-/textgebundene Vektoren und Wiederholung des Hintergrundlaufs.
Embeddings und Modellantworten werden in diesen Regressionen simuliert.
