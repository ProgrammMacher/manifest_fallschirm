# Billing – Analyse Rücksprung gefilterte Rechnungsübersicht

Stand: 05.12.2026

## Ursprüngliches Problem

Workflow:

Offene Rechnungen filtern
→ Rechnung öffnen
→ Status ändern
→ zurück zur gefilterten Liste

Ergebnis:

Nach Statusänderung ging der Filterzustand verloren und die Anwendung sprang auf die ungefilterte Rechnungsübersicht.

---

## Bereits erfolgreich umgesetzt

### GET-Filterarchitektur

Rechnungsliste verwendet jetzt URL-Parameter:

Beispiel:

`/billing/invoices?status=open&sort=inv_desc&period=all`

Vorteile:

- F5 funktioniert
- Filterzustände bleiben erhalten
- Return-URL kann Filterzustand übernehmen

---

### Erfolgreich getesteter Workflow

Gefilterte Liste

`/billing/invoices?status=open&sort=inv_desc&period=all`

↓

Rechnung öffnen

`/billing/invoice/204?return_url=/billing/invoices?status=open&sort=inv_desc&period=all`

↓

Zurück-Button

↓

Rückkehr zur gefilterten Liste

✅ **funktioniert**

---

## Auffälliger Fehler

Workflow:

Gefilterte Liste
→ Rechnung öffnen
→ Status speichern

Ergebnis:

Vorher:

`/billing/invoice/204?return_url=/billing/invoices?status=open&sort=inv_desc&period=all`

Nachher:

`/billing/invoice/226`

**Der gesamte `return_url`-Parameter geht verloren.**

---

## Analyseergebnisse

### `invoice_pay()`
bereits auf `get_return_url()` umgestellt ✅

### `invoice_mark_paid()`
bereits auf `get_return_url()` umgestellt ✅  

### `invoice_set_payment_state()`
- ursprünglich: `return redirect(url_for(...))`
- später angepasst auf: `return redirect(get_return_url(...))` ✅
- **Datei:** `app/routes/billing.py`, **Zeile 4785**

---

## Formular-Updates

Mehrere Formulare wurden mit `{{ return_url_hidden() }}` ergänzt.

**Besonders relevant:**
- Formular "Zahlungsstatus ändern"
- **Action:** `billing.invoice_set_payment_state`
- **Datei:** `app/templates/billing/invoice_detail.html`, **Zeile 1479-1495`

**Jedoch Template-Probleme identifiziert:**
- Zeile 1482: `\\t\\t{{ return_url_hidden() }}` (korrupt - doppelte Backslashes)
- Zeilen 1483-1484: ZWEI Label-Zeilen, eine mit Escapes, eine ohne
- **Folge:** Das `return_url_hidden()` Makro wird möglicherweise nicht korrekt gerendert

---

## Aktueller Stand der Untersuchung

### 1. `get_return_url()`-Logik funktioniert ✅
- Prüft `request.args.get('return_url')` (GET-Parameter)
- Prüft `request.form.get('return_url')` (POST/POST-Parameter)
- Falls vorhanden und validiert: wird für Redirect verwendet
- Falls nicht: `url_for(default_endpoint, **default_kwargs)`

### 2. Route `invoice_set_payment_state()` korrigiert ✅
```python
# app/routes/billing.py, Zeile 4785
return redirect(get_return_url("billing.invoice_detail", invoice_id=invoice_id))
```

### 3. Template hat strukturelle Probleme ⚠️
- Korrupte Zeile mit doppelten Backslashes
- Doppelte Label-Zeilen
- **Vermutung:** `{{ return_url_hidden() }}` wird nicht korrekt gerendert
- **Konsequenz:** Kein `<input type="hidden" name="return_url">` im Formular

### 4. Ungeklärt: Warum `/billing/invoice/226`? ❓
- `url_for("billing.invoice_detail", invoice_id=204)` sollte `/billing/invoice/204` erzeugen
- Aber App landet bei `/billing/invoice/226`
- **Hypothese:** Rechnung mit `id=204` hat `seq_number=226`
- **Möglicher Mechanismus:** URL-Normalisierung/Redirect zu kanonischer URL

---

## Offene Fragen

1. **Wird `return_url` tatsächlich im Formular übertragen?**
   - Gerendertes HTML prüfen: `<input type="hidden" name="return_url" value="...">`
   - Browser DevTools: Network-Tab, POST-Request prüfen

2. **Enthält das gerenderte Formular ein hidden field `return_url`?**
   - View-Source der Detailseite prüfen
   - Nach `name="return_url"` suchen

3. **Warum erscheint anschließend `invoice/226`?**
   - `url_for("billing.invoice_detail", invoice_id=204)` → `/billing/invoice/204`
   - Aber Redirect zu `/billing/invoice/226`
   - Gibt es einen autom. Redirect wenn `seq_number ≠ id`?

4. **Existiert weitere Logik beim Übergang zur Detailansicht?**
   - `_get_invoice_by_display_number()` sucht zuerst nach `seq_number`
   - Falls nicht gefunden: `Invoice.query.get(id)` (Rückwärtskompatibilität)
   - **Aber kein** Redirect in `invoice_detail()` für diesen Fall gefunden

---

## Technische Details

### Makro `return_url_hidden()`
```jinja2
{% macro return_url_hidden(return_url='') %}
  {# Hidden-Field für Return-URL in Formularen #}
  {# Priorität: 1. Makro-Parameter, 2. request.args, 3. request.form #}
  {% if return_url is defined %}
    <input type="hidden" name="return_url" value="{{ return_url }}">
  {% elif request and request.args.get('return_url') %}
    <input type="hidden" name="return_url" value="{{ request.args.get('return_url') }}">
  {% elif request and request.form.get('return_url') %}
    <input type="hidden" name="return_url" value="{{ request.form.get('return_url') }}">
  {% else %}
    <input type="hidden" name="return_url" value="">
  {% endif %}
{% endmacro %}

---

### Funktion `get_return_url()`
```python
def get_return_url(default_endpoint=None, **default_kwargs):
    # 1. GET-Parameter
    return_url = request.args.get('return_url')
    
    # 2. POST-Parameter  
    if not return_url and request.method == 'POST':
        return_url = request.form.get('return_url')
    
    # 3. Validieren und verwenden
    if return_url and validate_return_url(return_url):
        return return_url
    
    # 4. Default-Endpunkt
    if default_endpoint:
        return url_for(default_endpoint, **default_kwargs)
    
    # 5. Referrer (falls validiert)
    if request.referrer and validate_return_url(request.referrer):
        return request.referrer
    
    # 6. Finaler Fallback
    return url_for('pwa.pwa_index')
```

---

## Empfehlung für weitere Analyse

**Schwerpunkt:**
1. `invoice_set_payment_state()`
2. `invoice_detail()` 
3. `return_url_hidden()` Makro
4. `get_return_url()` Funktion

**Nicht erneut analysieren** (funktioniert bereits):
- GET-Filter Architektur
- `back_button()` Makro
- `detail_link()` Makro

**Konkrete nächste Schritte:**
1. Template-Zeile korrigieren: `\\t\\t{{ return_url_hidden() }}` → `\t\t{{ return_url_hidden() }}`
2. Doppelte Label-Zeile entfernen
3. Gerendertes HTML prüfen (View-Source)
4. Browser DevTools: POST-Request prüfen
5. Debug-Logs in `get_return_url()` für `return_url`-Werte

**Critical Path:**
```
GET /billing/invoice/204?return_url=...  # return_url in request.args
  → Jinja2 rendert {{ return_url_hidden() }}
  → Sollte erzeugen: <input type="hidden" name="return_url" value="...">
POST /billing/invoice/204/set_payment_state  # return_url sollte in request.form sein
  → get_return_url() sucht in request.form
  → Findet return_url → Redirect zu return_url
  → Findet nicht → url_for(...) → /billing/invoice/204
```

---

## Dateien und Zeilen

### Bereits korrigiert:
- `app/routes/billing.py:4785` - `return redirect(get_return_url(...))`

### Korrekturbedarf:
- `app/templates/billing/invoice_detail.html:1482-1484` - Template-Korruption
  - Zeile 1482: `\\t\\t{{ return_url_hidden() }}` → `\t\t{{ return_url_hidden() }}`
  - Zeile 1483: Doppelte Label-Zeile entfernen

### Fertige Komponenten:
- `app/helpers/navigation.py:48-86` - `get_return_url()` Funktion ✅
- `app/templates/macros/navigation.html:127-145` - `return_url_hidden()` Makro ✅
- `app/routes/billing.py:3707` - `invoice_save()` verwendet `get_return_url()` ✅
- `app/routes/billing.py:4843` - `invoice_pay()` verwendet `get_return_url()` ✅
- `app/routes/billing.py:4899` - `invoice_mark_paid()` verwendet `get_return_url()` ✅
```