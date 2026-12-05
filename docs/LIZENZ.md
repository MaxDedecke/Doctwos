# Testlizenz mit Enddatum

Codena kann zeitlich begrenzt beim Kunden laufen und sperrt sich danach selbst. Das ersetzt den
Vertrag nicht (Testlizenz-Vereinbarung mit Verbot von Umgehung und Reverse Engineering), sorgt aber
dafür, dass Weiterarbeiten nach Ablauf eine bewusste Manipulation der Software erfordert.

**Grenze:** Backend und Parser liegen als Python-Quelltext im Image. Wer Root auf dem Host hat, kann
die Prüfung entfernen. Stufe 1+2 (dieses Dokument) verhindert versehentliche und beiläufige
Weiternutzung, inklusive Zurückstellen der Systemuhr. Gegen gezielte Manipulation hilft erst Stufe 3
(kompilierte Module, kundenindividuelle Images), die noch nicht umgesetzt ist.

## Ablauf

| Zeitraum | Zustand | Verhalten |
|---|---|---|
| bis 14 Tage vor Ende | `valid` | normal |
| letzte 14 Tage | `expiring` | Hinweis unten in der Mitte, je Sitzung ausblendbar |
| nach dem letzten gültigen Tag, für `grace_days` (Standard 7) | `grace` | voller Funktionsumfang, roter Hinweis, nicht ausblendbar |
| danach | `expired` | Sperre |

Weitere Sperrgründe: `missing` (Testlizenz-Build ohne Lizenz), `invalid` (Signatur oder Format
falsch), `not_yet_valid`, `clock_rollback` (Systemuhr liegt mehr als 24 h vor einem bereits
erreichten Zeitpunkt).

**Gesperrt** heißt:
- Das Backend beantwortet alle Anfragen mit 403 und `code: license_locked`. Das gilt auch für MCP
  und die CI-Schnittstelle.
- Erreichbar bleiben Anmeldung (`/auth/*`), Lizenz (`/license*`), Branding, Healthchecks und
  `DELETE`, damit der Kunde seine Daten entfernen kann.
- Der Parser-Worker startet keine Importe, Syncs oder Verknüpfungen mehr. Ein schon wartender Sync
  endet mit einer lesbaren Meldung an der Quelle. Log-Pflege und Diagnosepaket laufen weiter.
- Das Frontend zeigt statt der Anwendung die Sperrseite. Admins spielen dort eine neue Lizenz ein.
- Daten werden nie gelöscht. Nach dem Einspielen einer gültigen Lizenz ist alles wieder da.

## Testlizenz-Build

Ohne den Schalter laufen die Images wie bisher auch ohne Lizenz (Entwicklung,
Bestandsinstallationen). Eine eingespielte Lizenz gilt aber immer, auch in Images ohne den Schalter.

```bash
CODENA_LICENSE_REQUIRED=1 scripts/build-offline-bundle.sh trial-kunde-20261205
```

Der Schalter legt `/etc/codena/license-required` in Backend- und Parser-Image an, als Datei statt
als Umgebungsvariable, die sich per `.env` abschalten ließe. `BUILD_MANIFEST.txt` im Bundle nennt
`License required: 1`.

## Lizenz ausstellen

Der private Signierschlüssel liegt außerhalb des Repositorys, Standard
`~/.config/codena/license-signing-key.pem` (Pfad über `CODENA_LICENSE_KEY` änderbar). Er muss
gesichert werden: Wer ihn hat, kann beliebige Lizenzen ausstellen. Geht er verloren, braucht es
einen neuen Schlüssel und neue Images.

```bash
python3 scripts/codena_license.py issue --customer "Kunde AG" --until 2027-01-31 --out kunde-ag.lic
```

```bash
python3 scripts/codena_license.py show kunde-ag.lic
```

Optionen von `issue`:
- `--from JJJJ-MM-TT`: Beginn, Standard heute.
- `--grace-days N`: Nachfrist, Standard 7.
- `--kind full`: Volllizenz, dann ist `--until` optional (unbefristet).

Der Kunde spielt die Datei im Konfigurationsdialog unter **Lizenz** ein, bei Sperre direkt auf der
Sperrseite. Verlängern heißt: neue Datei ausstellen und einspielen, ohne Neuinstallation.

Neuer Schlüssel: `python3 scripts/codena_license.py keygen --key-id codena-JJJJ-MM` und den
ausgegebenen öffentlichen Schlüssel in `TRUSTED_KEYS`
(`packages/codena-models/codena_models/licensing.py`) ergänzen. Alte Schlüssel bleiben dort,
solange mit ihnen signierte Lizenzen im Umlauf sind.

## Format

Die Lizenzdatei ist JSON mit diesen Feldern:
- `format`: `codena-license/1`
- `key_id`
- `payload`: base64url
- `signature`: Ed25519 über die Payload-Bytes

Die Payload enthält `license_id`, `customer`, `kind` (`trial`/`full`), `issued_at`, `valid_from`,
`valid_until` (letzter gültiger Tag, UTC) und `grace_days`. Gespeichert wird sie in der Tabelle
`license_state` (eine Zeile).

## Schutz gegen zurückgestellte Uhr

Die Prüfung rechnet mit dem spätesten bekannten Zeitpunkt aus diesen Quellen:
- Systemuhr
- Ausstellungszeit der Lizenz
- `license_state.clock_high_water`: die höchste je gesehene Uhrzeit, steigt nur
- letzte Anmeldung (`users.last_login_at`)
- letzter Sync (`knowledge_sources.last_synced_at`)

Liegt die Systemuhr mehr als 24 h davor, sperrt Codena (`clock_rollback`).

War die Uhr versehentlich vorgestellt und ist korrigiert:
- Eine **neu ausgestellte** Lizenz (späteres `issued_at` als die eingespielte) setzt
  `clock_high_water` zurück.
- Das erneute Einspielen der alten Lizenz setzt nichts zurück.
- Liegen Anmelde- oder Sync-Zeitpunkte in der Zukunft, müssen diese per SQL korrigiert werden
  (Support-Fall).

## Code

- `packages/codena-models/codena_models/licensing.py`: Format, Signatur, Bewertung (ohne Datenbank)
- `packages/codena-models/codena_models/license_state.py`: Speichern, Zeitzeugen, Zwischenspeicher
- `backend/core/license_gate.py`: Middleware
- `backend/api/license.py`: Status, Details, Upload
- `parser/core/license_gate.py`: Task-Basisklasse des Workers
- `frontend/components/license/`, `frontend/components/settings/tabs/LicenseSettingsTab.tsx`
- `scripts/codena_license.py`: Signierwerkzeug
