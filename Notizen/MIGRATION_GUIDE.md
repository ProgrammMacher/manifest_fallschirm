# MIGRATION: Return-URL Navigation

## MODULE ZU MIGRIEREN
1. Aircraft
2. Flugplätze  
3. Loads
4. Billing

## SCHRITT 1: MAKROS IMPORTIEREN
```jinja2
{% from "macros/navigation.html" import 
    detail_link, edit_link, return_url_hidden, back_button 
%}
```

## SCHRITT 2: TEMPLATES ANPASSEN

### list.html
```jinja2
<!-- Vorher: -->
<a href="{{ url_for('aircraft.edit_aircraft', id=aircraft.id) }}">

<!-- Nachher: -->
{{ edit_link('aircraft.edit_aircraft', aircraft.id, text='Bearbeiten') }}
{{ detail_link('aircraft.detail_aircraft', aircraft.id, text='Details') }}
```

### detail.html
```jinja2
<!-- Nachher: -->
{{ edit_link('aircraft.edit_aircraft', aircraft.id, text='Bearbeiten') }}
```

### form.html (KRITISCH!)
```jinja2
<form method="POST">
  {{ return_url_hidden(return_url) }}  <!-- MUST HAVE! -->
  
  <!-- Formular-Inhalt -->
  
  {{ back_button('aircraft.list_aircrafts', css_class='btn btn-secondary') }}
</form>
```

## SCHRITT 3: ROUTEN ANPASSEN (KRITISCH!)

### 3.1 Bei Validierungsfehlern (EDIT/CREATE)
```python
if field_errors:
    return render_template(
        "aircraft/form.html",
        aircraft=aircraft,
        field_errors=field_errors,
        form_data=request.form,
        return_url=request.form.get('return_url', ''),  # 👈 MUST COPY!
    )
```

### 3.2 Nach erfolgreichem Speichern
```python
return_url = request.form.get('return_url', '')
if return_url:
    return redirect(return_url)
else:
    return redirect(url_for('aircraft.list_aircrafts'))
```

### 3.3 Bei Exception
```python
except Exception:
    db.session.rollback()
    flash("Fehler", "danger")
    return render_template(
        "aircraft/form.html",
        aircraft=aircraft,
        field_errors={},
        form_data=request.form,
        return_url=request.form.get('return_url', ''),  # 👈 MUST COPY!
    ), 500
```

## TESTING CHECKLISTE

1. **Normale Navigation:**
   - Gefilterte Liste → Bearbeiten → Speichern → Zurück zur Liste ✓

2. **Validierungsfehler:**
   - Liste → Bearbeiten → Fehler → return_url bleibt erhalten ✓  
   - Korrektur → Speichern → Zurück zur Liste ✓

3. **Abbrechen-Button:**
   - Liste → Bearbeiten → Abbrechen → Zurück zur Liste ✓

4. **Direkter Aufruf:**
   - /aircrafts/edit/1 (ohne return_url) → Speichern → Standardliste ✓

## HÄUFIGE FEHLER

❌ **Fehler:** return_url geht bei Validierungsfehlern verloren  
✅ **Lösung:** `return_url=request.form.get('return_url', '')` in Route nicht vergessen!

❌ **Fehler:** Abbrechen führt zu Standardliste  
✅ **Lösung:** `back_button()` Makro verwenden, nicht direkten Link

❌ **Fehler:** Bearbeiten-Links funktionieren nicht mit Filtern  
✅ **Lösung:** `edit_link()` statt `url_for()` verwenden

## REFERENZ-CODE

**Personen-Modul kopieren:**
- `app/routes/person.py` - Zeilen ~758, 783, 834 (return_url Parameter)
- `app/templates/person/list.html` - edit_link(), detail_link()
- `app/templates/person/form.html` - return_url_hidden(return_url)

**Anpassungen:**
- `person` → `aircraft`, `persons` → `aircrafts`
- `person.edit_person` → `aircraft.edit_aircraft`

## PRIORITÄTSREIHENFOLGE

`return_url_hidden()` sucht:

1. **Makro-Parameter** (von Route bei Validierungsfehlern) ✓
2. **GET-Parameter** (normale Navigation)  
3. **POST-Parameter** (Fallback)
4. **Leer** (Standard)

## MIGRATIONSPROZESS

### Pro Modul:
1. ✅ Templates anpassen (Schritt 2)
2. ✅ Routen anpassen (Schritt 3 - KRITISCH!)
3. ✅ Tests durchführen
4. ✅ Deployment

### Geschätzte Zeit:
- **Aircraft:** 1-2 Stunden
- **Flugplätze:** 2-3 Stunden  
- **Loads:** 3-4 Stunden
- **Billing:** 4-5 Stunden

## BEI PROBLEMEN

1. **Personen-Referenz prüfen**
2. **Logging:** `print(f"return_url: {request.form.get('return_url')}")`
3. **Template debuggen:** `{{ return_url }}` ausgeben
4. **Browser DevTools:** Network → Form Data prüfen

---

**Referenz:** Personen-Modul ✅  
**Nächste:** Aircraft → Flugplätze → Loads → Billing