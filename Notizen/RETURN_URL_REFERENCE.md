# RETURN-URL NAVIGATION - REFERENZIMPLEMENTIERUNG

## PROBLEM
- Filter/Suche gingen nach Bearbeiten verloren
- Rückkehr immer zur Standardliste (/persons/ statt /persons/?filters=...)

## LÖSUNG: 4 MAKROS

### 1. detail_link() - Liste → Detail
```jinja2
{{ detail_link('person.detail_person', person.id, text='Details') }}
```
- Erstellt URL mit `return_url=aktuelle_Liste`

### 2. edit_link() - Detail/Liste → Bearbeiten  
```jinja2
{{ edit_link('person.edit_person', person.id, text='Bearbeiten') }}
```
- Liest `return_url` aus `request.args` oder erstellt aus aktueller URL

### 3. return_url_hidden() - Formular-Feld
```jinja2
{{ return_url_hidden(return_url) }}
```
- **Priorität:** 1. Makro-Param → 2. GET args → 3. POST form
- KRITISCH für Validierungsfehler!

### 4. back_button() - Abbrechen-Button
```jinja2
{{ back_button('person.list_persons', css_class='btn btn-secondary') }}
```
- Navigiert zu `return_url` oder `default_endpoint`

## NAVIGATIONS-KETTE
```
Liste (/persons/?filters=X)
  → detail_link() → return_url=Liste
  → Detail (/detail/123?return_url=ENCODED)
  → edit_link() → return_url aus args  
  → Bearbeiten (/edit/123?return_url=ENCODED)
  → return_url_hidden() → hidden field
  → POST mit return_url im Body
  → Route: redirect(return_url)
  → zurück zu Liste mit Filtern ✓
```

## KRITISCH: VALIDIERUNGSFEHLER

### Routen-FIX (person.py):
```python
if field_errors:
    return render_template(
        "person/form.html",
        person=person,
        field_errors=field_errors,
        form_data=request.form,
        return_url=request.form.get('return_url', ''),  # MUST HAVE!
    )
```

### Makro-Priorität:
```jinja2
{% macro return_url_hidden(return_url='') %}
  {% if return_url is defined %}
    {# 1. Von Route (nach Validierungsfehler) #}
    <input name="return_url" value="{{ return_url }}">
  {% elif request.args.get('return_url') %}
    {# 2. Aus GET #}
    <input name="return_url" value="{{ request.args.get('return_url') }}">
  {% elif request.form.get('return_url') %}
    {# 3. Aus POST #}
    <input name="return_url" value="{{ request.form.get('return_url') }}">
  {% else %}
    <input name="return_url" value="">
  {% endif %}
{% endmacro %}
```

## BETROFFENE DATEIEN

### Kern:
- `app/templates/macros/navigation.html` - 4 Makros

### Person-Modul:
- `app/routes/person.py` - 3 Stellen für Validierungsfehler
- `app/templates/person/list.html` - detail_link(), edit_link()
- `app/templates/person/detail.html` - edit_link()
- `app/templates/person/form.html` - return_url_hidden(return_url), back_button()

## GETESTETE SCENARIOS ✓
- ✅ Gefilterte Liste → Bearbeiten → Speichern → Liste
- ✅ Liste → Detail → Bearbeiten → Speichern → Liste  
- ✅ Validierungsfehler → Korrektur → Liste (BUG FIXED!)
- ✅ Abbrechen-Button → Zurück zur Liste
- ✅ Direkter Aufruf (kein return_url) → Standardliste
- ✅ Lange URLs / Sonderzeichen / leere URLs

## MIGRATION FÜR ANDERE MODULE

### 1. Templates:
```jinja2
<!-- In LIST-Template: -->
{{ edit_link('aircraft.edit_aircraft', aircraft.id, text='Bearbeiten') }}

<!-- In FORM-Template: -->
{{ return_url_hidden(return_url) }}
{{ back_button('aircraft.list_aircrafts', css_class='btn btn-secondary') }}
```

### 2. Routen (CRITICAL!):
```python
# Bei Validierungsfehlern:
if field_errors:
    return render_template(
        "aircraft/form.html",
        aircraft=aircraft,
        field_errors=field_errors,
        form_data=request.form,
        return_url=request.form.get('return_url', ''),  # MUST COPY!
    )

# Nach Speichern:
return_url = request.form.get('return_url', '')
if return_url:
    return redirect(return_url)
else:
    return redirect(url_for('aircraft.list_aircrafts'))
```

### 3. Testing-Checkliste:
- [ ] Normale Navigation mit Filtern
- [ ] Validierungsfehler mit return_url-Erhalt
- [ ] Abbrechen-Button funktioniert
- [ ] Direkte URLs (ohne Kontext)

## BEST PRACTICES

### ✅ DO
- `return_url=request.form.get('return_url', '')` bei `render_template()`
- `return_url_hidden(return_url)` in ALLEN Formularen
- Tests mit verschiedenen Filter-Kombinationen

### ❌ DON'T
- Direkte `url_for()` für Navigation
- Komplexe Helper-Funktionen
- return_url unverschlüsselt speichern

## REFERENZIMPLEMENTIERUNG
- ✅ Personen-Modul vollständig
- ✅ 4 Makros + Route-Fixes
- ✅ Validierungsfehler-Bug behoben
- ✅ Dokumentiert
- ✅ Für Aircraft, Flugplätze, Loads, Billing kopierbar

---

**Nächste Schritte:**
1. Aircraft-Modul migrieren
2. Flugplätze-Modul migrieren  
3. Loads-Modul migrieren
4. Billing-Modul migrieren

*Status: ✅ Produktiv - Referenz*  
*Datum: 5.12.2026*