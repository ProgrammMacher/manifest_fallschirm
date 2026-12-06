# Return-URL Navigation - Referenzimplementierung (Personen-Modul)

## 1. Ausgangsproblem

### Symptome vor der Implementierung:
- Benutzer navigierte von einer gefilterten Personenliste zur Detail- oder Bearbeitungsansicht
- Nach der Bearbeitung kehrte die Anwendung immer zur **Standardliste** (`/persons/`) zurück
- **Alle Filtereinstellungen gingen verloren**: Suchfilter, Statusfilter, Sortierung
- Dies führte zu einer schlechten User Experience, da Benutzer ihre Filterung jedes Mal neu anwenden mussten

### Technische Ursache:
- Die Navigation verwendete einfache `url_for()` Aufrufe ohne Berücksichtigung des aktuellen Kontexts
- Keine Kette zwischen List-, Detail- und Edit-Ansichten
- Bei POST-Requests (speichern) waren keine Informationen über die ursprüngliche Navigation verfügbar

## 2. Implementierte Lösung

### Makros in `app/templates/macros/navigation.html`:

#### 2.1 `detail_link(endpoint, person_id, text='Details', css_class='')`
```jinja2
{# Navigation von Liste → Detail #}
{# Erzeugt URL mit return_url=aktuelle_LISTEN_URL #}
```

**Funktion:**
- Liest die aktuelle URL aus `request.url`
- Codiert sie als `return_url` Parameter
- Wird in der Personenliste (`list.html`) verwendet

#### 2.2 `edit_link(endpoint, person_id, text='Bearbeiten', css_class='', icon='')`
```jinja2
{# Navigation von Detail → Bearbeiten ODER Liste → Bearbeiten #}
{# Liest return_url aus request.args #}
```

**Funktion:**
- Hat Zugriff auf `request.args.get('return_url')`
- Auf Detail-Seite: `return_url` enthält die gefilterte Listen-URL
- Auf Liste-Seite: erzeugt `return_url` aus aktueller URL
- **Priorität**: `request.args.get('return_url')` → aktuelle URL

#### 2.3 `return_url_hidden(return_url='')`
```jinja2
{# Hidden-Field für Return-URL in Formularen #}
{# Priorität: 1. Makro-Parameter → 2. GET args → 3. POST form #}
```

**Funktion:**
- Wird im Bearbeitungs-Formular (`form.html`) verwendet
- Bewahrt die `return_url` über POST-Requests hinweg
- **Kritisch für Validierungsfehler**: Extrahiert `return_url` aus `request.form`

#### 2.4 `back_button(default_endpoint='', css_class='')`
```jinja2
{# Zurück-Button mit Return-URL Unterstützung #}
{# Navigiert zu return_url oder default_endpoint #}
```

**Funktion:**
- Wird bei "Abbrechen" oder "Zurück" Buttons verwendet
- Navigiert zur `return_url` falls vorhanden
- Fallback auf `default_endpoint`

## 3. Ablauf der Return-URL-Kette

### Normaler Ablauf (ohne Validierungsfehler):

```
GET /persons/?filters=members,teacher&sort=last_name                     (1) Liste
    ↓ detail_link(person_id) → return_url=/persons/?filters=members,teacher&sort=last_name
GET /persons/detail/123?return_url=ENCODED_FILTERED_URL                  (2) Detail
    ↓ edit_link(person_id) → return_url aus request.args lesen
GET /persons/edit/123?return_url=ENCODED_FILTERED_URL                    (3) Bearbeiten
    ↓ return_url_hidden() → <input name="return_url" value="ENCODED_FILTERED_URL">
POST /persons/edit/123 (Formular mit return_url im Body)                 (4) Speichern
    ↓ Route: redirect(return_url or url_for('person.list_persons'))
GET /persons/?filters=members,teacher&sort=last_name                     (5) Rückkehr ✓
```