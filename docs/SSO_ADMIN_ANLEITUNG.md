# SSO in Codena konfigurieren

Diese Anleitung richtet sich an Codena-Administratoren und beschreibt die Einrichtung von Single Sign-On über OpenID Connect (OIDC). Unterstützt werden unter anderem Keycloak, Microsoft Entra ID, Okta und Authentik.

SSO ergänzt den lokalen Passwort-Login. Der lokale Login bleibt als Notfall- und Administrationszugang erhalten.

## 1. Voraussetzungen

Benötigt werden:

- ein erreichbarer OIDC-Identity-Provider (IdP),
- die Issuer-URL des IdP,
- eine Client-ID,
- ein Client-Secret für einen vertraulichen OIDC-Client,
- eine von Browser und IdP erreichbare Codena-Adresse.

`API_URL` muss auf die öffentliche Backend-Adresse zeigen. Die Redirect-URI wird daraus automatisch gebildet:

```text
<API_URL>/auth/oidc/callback
```

Beispiel:

```text
https://codena.example.com/auth/oidc/callback
```

Diese URI muss im IdP exakt eingetragen werden. Schon ein anderer Hostname, Port, Pfad oder ein zusätzlicher Slash führt zu einem Redirect-Fehler.

## 2. OIDC-Client im IdP anlegen

Im Identity-Provider einen neuen OIDC-Client anlegen:

- Flow: Authorization Code / Standard Flow
- Client-Typ: vertraulich (`confidential`), sofern der IdP diese Unterscheidung anbietet
- Redirect-URI: die aus `API_URL` gebildete URI
- Scopes: mindestens `openid`, zusätzlich `profile` und `email`
- Client-Secret: erzeugen und sicher aufbewahren

Die genaue Bezeichnung der Einstellungen hängt vom IdP ab. Für Keycloak ist die Issuer-URL normalerweise die Realm-URL, zum Beispiel:

```text
https://sso.example.com/realms/codena
```

Für Microsoft Entra ID stehen Registrierung, Issuer und Besonderheiten in Abschnitt 9.

## 3. Codena konfigurieren

In der `.env` des Codena-Deployments folgende Werte setzen:

```dotenv
API_URL=https://codena.example.com
FRONTEND_URL=https://codena.example.com

OIDC_ISSUER=https://sso.example.com/realms/codena
OIDC_CLIENT_ID=codena
OIDC_CLIENT_SECRET=<geheimes-client-secret>
```

SSO wird nur aktiviert, wenn alle drei `OIDC_*`-Werte gesetzt sind. Die Namen sind fest vorgegeben; insbesondere heißt die Variable `OIDC_ISSUER`, nicht `OIDC_ISSUER_URL`.

Die Änderungen übernehmen:

```sh
docker compose up -d
```

`docker compose restart` reicht für `.env`-Änderungen nicht zuverlässig aus, weil Compose die Variablen beim Erzeugen des Containers übergibt.

## 4. Rollen und Teams automatisch zuordnen

Ohne zusätzliche Konfiguration wird jeder neue SSO-Nutzer als normaler Codena-Nutzer (`user`) angelegt. Teams und Administratorrechte werden dann manuell unter **Einstellungen → Nutzer** vergeben.

### Standard-Team

Alle neuen SSO-Nutzer können automatisch einem vorhandenen Codena-Team zugeordnet werden:

```dotenv
OIDC_DEFAULT_TEAM=Alle Mitarbeiter
```

Das Team muss in Codena bereits existieren. Nicht vorhandene Teams werden nicht automatisch angelegt.

### IdP-Rollen zu Superusern abbilden

Nur ausdrücklich benannte IdP-Rollen dürfen Administratorrechte erhalten:

```dotenv
OIDC_ADMIN_ROLES=codena-admin,codena-superuser
```

Besitzt ein SSO-Nutzer eine dieser Rollen, erhält er in Codena die Rolle `superuser`. Ist `OIDC_ADMIN_ROLES` gesetzt, wird die Codena-Rolle bei jedem SSO-Login anhand der IdP-Rollen synchronisiert. Deshalb sollten hier nur vertrauenswürdige, eng gefasste Rollen stehen.

### IdP-Gruppen oder Rollen auf Codena-Teams abbilden

Als JSON:

```dotenv
OIDC_TEAM_MAPPING={"developers":"Entwicklung","operations":"Betrieb"}
```

Oder als kurze Kommaliste:

```dotenv
OIDC_TEAM_MAPPING=developers=Entwicklung,operations=Betrieb
```

Die Zielteams müssen vorher in Codena angelegt werden. Die Synchronisation fügt die passenden Teammitgliedschaften hinzu und entfernt keine manuell vergebenen Mitgliedschaften.

### Abweichende Claim-Namen

Standardmäßig liest Codena Rollen aus `roles` und Gruppen aus `groups`. Für abweichende Claim-Namen oder verschachtelte Claims können die Pfade angepasst werden:

```dotenv
OIDC_ROLES_CLAIM=realm_access.roles
OIDC_GROUPS_CLAIM=groups
```

Codena wertet ausschließlich das **ID-Token** aus. Rollen und Gruppen müssen dort ankommen; was nur im Access-Token steht, sieht Codena nicht. Stehen `realm_access.roles` oder `resource_access.*.roles` im ID-Token, werden sie zusätzlich berücksichtigt. Für andere IdPs die tatsächlich gelieferten Claims mit deren Token-/Claim-Ansicht prüfen (Entra ID: App-Rollen oder Gruppen-Claim, siehe Abschnitt 9; Okta: Groups-Claim im Authorization Server).

Fehlen bei gesetztem `OIDC_ADMIN_ROLES` oder `OIDC_TEAM_MAPPING` alle Rollen- und Gruppen-Claims im ID-Token, schreibt das Backend beim Login eine Warnung ins Log („enthält keine Rollen- oder Gruppen-Claims“). Bei einem Nutzer, der im IdP tatsächlich keine Rolle und keine Gruppe hat, ist sie harmlos. Achtung: Mit gesetztem `OIDC_ADMIN_ROLES` wird ein Nutzer ohne passende Rolle bei jedem Login auf `user` zurückgesetzt, auch wenn er in Codena von Hand zum Superuser gemacht wurde.

### Keycloak: Rollen und Gruppen ins ID-Token aufnehmen

Ab Werk legt Keycloak (geprüft mit 26.8) Realm-Rollen **nur ins Access-Token** und Gruppen in **gar kein** Token. Ohne die folgenden zwei Mapper bleiben Admin-Rolle und Team-Zuordnung wirkungslos, der Login selbst funktioniert aber. Im Keycloak-Adminbereich unter *Clients → `<client>` → Client scopes → `<client>-dedicated` → Add mapper → By configuration*:

| Mapper-Typ | Name | Token Claim Name | Weitere Einstellungen |
|---|---|---|---|
| User Realm Role | `roles` | `roles` | Multivalued an, **Add to ID token an** |
| Group Membership | `groups` | `groups` | Full group path **aus**, **Add to ID token an** |

Prüfen unter *Client scopes → Evaluate*: Nutzer wählen, „Generated ID token“ muss `roles` und `groups` enthalten. Codena liest danach mit den Standardwerten (`OIDC_ROLES_CLAIM`/`OIDC_GROUPS_CLAIM` leer lassen).

### Uhrzeit

IdP und Codena-Server sollten per NTP synchronisiert sein. Codena toleriert bis zu 60 Sekunden Abweichung bei der Prüfung von `iat`/`nbf`/`exp`; größere Abweichungen führen zu „Identity Provider hat ein ungültiges ID-Token geliefert“.

## 5. Einrichtung in der Codena-Oberfläche prüfen

Mit einem lokalen Codena-Administrator anmelden und **Einstellungen → System & SSO** öffnen.

Dort stehen zur Verfügung:

- SSO-Status, Issuer und Client-ID,
- Status des Client-Secrets, ohne das Secret anzuzeigen,
- die kopierbare Redirect-URI,
- **IdP-Verbindung testen** für die OIDC-Discovery,
- eine Mapping-Simulation für Rollen und Gruppen,
- die konfigurierten Zielteams und deren Existenz in Codena.

Die Oberfläche zeigt die Konfiguration nur an und testet sie. Änderungen an `.env` werden weiterhin auf dem Server vorgenommen und anschließend mit `docker compose up -d` übernommen.

## 6. Erster Login

1. Prüfen, dass die SSO-Schaltfläche auf der Codena-Anmeldeseite erscheint.
2. Mit einem Testkonto des IdP anmelden.
3. Prüfen, ob der Nutzer unter **Einstellungen → Nutzer** angelegt wurde.
4. Rolle und Teamzuordnung kontrollieren.
5. Erst danach die Einrichtung für weitere Benutzer freigeben.

Der erste SSO-Nutzer erhält nur dann automatisch Zugriff auf Inhalte, wenn ein passendes Standard-Team oder Mapping konfiguriert ist. Ohne Teamzuordnung kann ein Administrator den Nutzer nachträglich einem Team zuweisen.

## 7. Fehlersuche

### Keine SSO-Schaltfläche

Prüfen, ob alle drei Variablen im Backend-Container vorhanden sind:

```sh
docker compose exec backend-api env | grep '^OIDC_'
```

Danach die Container mit `docker compose up -d` neu erzeugen.

### Redirect-URI wird vom IdP abgelehnt

`API_URL` prüfen und die daraus gebildete URI exakt im IdP eintragen:

```text
<API_URL>/auth/oidc/callback
```

`API_URL` muss die Adresse sein, die der Browser erreicht. `localhost` funktioniert nur, wenn der Browser auf demselben Rechner wie der Codena-Server läuft.

### Verbindungstest schlägt fehl

- `OIDC_ISSUER` auf Schreibfehler und den richtigen Realm/Tenant prüfen.
- Vom Backend-Container aus muss `https://<issuer>/.well-known/openid-configuration` erreichbar sein.
- Proxy-, Firewall- und DNS-Regeln prüfen.
- Backend-Logs ansehen:

```sh
docker compose logs --tail=100 backend-api
```

### Login klappt, aber Admin-Rolle oder Teams werden nicht vergeben

Fast immer fehlen Rollen oder Gruppen im ID-Token (siehe Abschnitt 4, „Keycloak: Rollen und Gruppen ins ID-Token aufnehmen“). Im Backend-Log steht dann beim Login „enthält keine Rollen- oder Gruppen-Claims“. Die Mapping-Simulation in **System & SSO** hilft erst, wenn die Claims tatsächlich ankommen.

### „Identity Provider hat ein ungültiges ID-Token geliefert“

Backend-Log prüfen. Steht dort `issued in the future` oder `expired`, weichen die Uhren von IdP und Codena-Server um mehr als 60 Sekunden ab: NTP auf beiden Hosts einrichten.

### Nutzer wird angelegt, sieht aber keine Projekte

Prüfen, ob `OIDC_DEFAULT_TEAM` oder `OIDC_TEAM_MAPPING` auf ein tatsächlich vorhandenes Codena-Team zeigt. Alternativ den Nutzer unter **Einstellungen → Nutzer** manuell einem Team zuweisen.

## 8. Sicherheit

- Codena und den IdP produktiv nur über HTTPS betreiben.
- Das Client-Secret niemals in Git, Screenshots oder Support-Tickets veröffentlichen.
- `OIDC_ADMIN_ROLES` nur mit ausdrücklich freigegebenen Admin-Rollen befüllen.
- Den lokalen Bootstrap-Administrator als Notfallzugang geschützt aufbewahren.
- Nach einer Änderung der IdP-Rollen mit einem Testkonto prüfen, ob Rolle und Teamzuordnung wie erwartet synchronisiert werden.

## 9. Microsoft Entra ID

Entra ID (früher Azure AD) ist ein gewöhnlicher OIDC-Anbieter; Codena braucht dafür keine Sonderbehandlung. Die Schritte unten folgen dem dokumentierten Verhalten von Entra. Ein Lauf gegen einen echten Entra-Tenant steht noch aus (echt geprüft ist bisher Keycloak 26.8, siehe `docs/DEPLOYMENT.md`).

### App registrieren

Im Microsoft Entra Admin Center unter *App registrations → New registration*:

- **Supported account types:** nur dieses Verzeichnis (*Single tenant*).
- **Redirect URI:** Plattform *Web*, Wert `<API_URL>/auth/oidc/callback`. Entra akzeptiert nur `https://`-Adressen; einzige Ausnahme ist `http://localhost`. Ein Codena-Server ohne TLS lässt sich mit Entra nicht anbinden.
- Unter *Certificates & secrets* ein **Client-Secret** anlegen. Der Wert wird nur einmal angezeigt. Codena unterstützt nur Secrets, keine Zertifikate.
- Unter *API permissions* genügen die delegierten Berechtigungen `openid`, `profile` und `email`. Ist die Nutzerzustimmung im Tenant abgeschaltet, muss ein Entra-Admin einmal *Grant admin consent* auslösen.

Werte für die `.env`:

```dotenv
OIDC_ISSUER=https://login.microsoftonline.com/<Directory (tenant) ID>/v2.0
OIDC_CLIENT_ID=<Application (client) ID>
OIDC_CLIENT_SECRET=<Secret-Wert>
```

Der Issuer muss die Tenant-ID enthalten. Mit `common` oder `organizations` liefert Entra einen Platzhalter statt des echten Issuers, und Codena lehnt jedes ID-Token ab.

### Zugriff auf zugewiesene Nutzer beschränken

Ab Werk darf sich jeder Nutzer des Tenants anmelden; Codena legt ihn beim ersten Login an und ordnet ihn gegebenenfalls `OIDC_DEFAULT_TEAM` zu. Deshalb unter *Enterprise applications → <App> → Properties* **Assignment required** auf **Yes** stellen und unter *Users and groups* nur die vorgesehenen Nutzer oder Gruppen zuweisen.

### Rollen und Teams über App-Rollen

Empfohlen ist, Admin-Rechte **und** Teams über App-Rollen abzubilden statt über Gruppen:

1. In der App-Registrierung unter *App roles* je Zweck eine Rolle anlegen, *Allowed member types* „Users/Groups“, zum Beispiel mit den Werten `Codena.Admin`, `Codena.Team.Entwicklung`, `Codena.Team.Betrieb`.
2. Unter *Enterprise applications → <App> → Users and groups* Nutzer oder Gruppen den Rollen zuweisen. Gruppen zuzuweisen setzt eine Entra-ID-P1-Lizenz voraus; ohne sie werden Nutzer einzeln zugewiesen.
3. In Codena:

```dotenv
OIDC_ADMIN_ROLES=Codena.Admin
OIDC_TEAM_MAPPING=Codena.Team.Entwicklung=Entwicklung,Codena.Team.Betrieb=Betrieb
```

Zugewiesene App-Rollen stehen ohne weitere Einstellung im Claim `roles` des ID-Tokens, `OIDC_ROLES_CLAIM` und `OIDC_GROUPS_CLAIM` bleiben leer. Codena wertet Rollen und Gruppen gemeinsam aus, deshalb funktioniert `OIDC_TEAM_MAPPING` auch mit Rollen.

### Wenn doch Gruppen verwendet werden

Unter *Token configuration → Add groups claim* den Gruppen-Claim für das ID-Token aktivieren, am besten mit der Auswahl „Groups assigned to the application“. Zu beachten:

- Entra liefert für Cloud-Gruppen die **Objekt-ID** (GUID), nicht den Namen. Das Mapping lautet dann zum Beispiel `OIDC_TEAM_MAPPING={"3f2a8c1e-…": "Entwicklung"}`.
- Ist ein Nutzer in mehr als 200 Gruppen, lässt Entra den Gruppen-Claim ganz weg und verweist stattdessen auf Microsoft Graph. Codena fragt Graph nicht ab; die Teamzuordnung fällt für diesen Nutzer still aus. Die Auswahl „Groups assigned to the application“ oder App-Rollen vermeiden das.

### E-Mail und Benutzername

Der Claim `email` ist bei Entra nicht garantiert. Unter *Token configuration → Add optional claim → ID* `email` hinzufügen; er kommt trotzdem nur, wenn beim Nutzer eine E-Mail-Adresse gepflegt ist. Fehlt er, bildet Codena den Benutzernamen aus `preferred_username` (meist der UPN, z. B. `max.muster-firma.de`) und lässt die E-Mail leer.

### App-Registrierung nicht neu anlegen

Codena erkennt SSO-Nutzer an `sub`. Bei Entra ist `sub` je App-Registrierung verschieden. Wird die Registrierung gelöscht und neu angelegt (neue Client-ID), legt Codena beim nächsten Login für jeden Nutzer ein **zweites Konto** an; Rollen und Teams lassen sich über das Mapping neu herstellen, persönliche Daten wie Chats hängen am alten Konto. Bei abgelaufenem Secret deshalb nur ein neues Secret in der bestehenden Registrierung erzeugen.

### Laufender Betrieb

- **Secret-Ablauf:** Entra-Secrets gelten höchstens 24 Monate. Nach Ablauf scheitert jeder SSO-Login mit „Anmeldung beim Identity Provider ist fehlgeschlagen“; im Backend-Log steht ein `AADSTS`-Fehlercode. Ablaufdatum im Betriebskalender führen und rechtzeitig ein neues Secret eintragen (`.env`, danach `docker compose up -d`).
- **Austritte:** Eine Sperre in Entra beendet keine laufende Codena-Sitzung; sie gilt bis zu 14 Tage weiter. Beim Offboarding das Codena-Konto zusätzlich unter **Einstellungen → Nutzer** deaktivieren.
- **Abmelden:** Die Abmeldung in Codena beendet nicht die Microsoft-Sitzung. Ein erneuter Klick auf SSO meldet ohne Passwortabfrage wieder an.
- **MFA und Conditional Access** greifen vollständig bei Microsoft; Codena muss dafür nichts einstellen.

### Netzwerk und Proxy

Das Backend ruft `https://login.microsoftonline.com` selbst auf (Discovery, Token-Austausch, Signaturschlüssel). Ausgehendes HTTPS dorthin muss erlaubt sein. Braucht das Netz einen Proxy: `docker-compose.yml` reicht keine Proxy-Variablen durch. Sie lassen sich für alle Container über die Docker-Client-Konfiguration des Betriebsnutzers setzen (`~/.docker/config.json`, Abschnitt `proxies`). Dort unbedingt `noProxy` mit den internen Dienstnamen füllen (`db,redis,ollama,backend-api,frontend,localhost,127.0.0.1` sowie interne Modell-Endpunkte), sonst laufen auch interne Aufrufe über den Proxy. Danach die Container mit `docker compose up -d --force-recreate` neu erzeugen.

In vollständig abgeschotteten Netzen ist Entra ID nicht erreichbar. Dort kommt ein lokaler IdP in Frage, etwa AD FS ab Version 2016 (spricht OIDC) oder Keycloak mit Anbindung an das Active Directory.
