"""
Einfache Return-URL Navigation Helper.
Nur drei Funktionen: Erzeugen, Validieren, Abrufen.
Keine automatischen URL-Transformationen.
"""
from flask import request, url_for
from urllib.parse import urlparse
import re


def create_return_url(target_url=None):
    """
    Erzeugt eine Return-URL für eine Ziel-URL.
    
    Die Return-URL wird aus der aktuellen Anfrage abgeleitet
    (mit allen Query-Parametern außer 'return_url' selbst).
    
    Args:
        target_url: Die URL, zu der navigiert werden soll (Detail/Edit)
    
    Returns:
        Target-URL mit 'return_url' Query-Parameter
    """
    if target_url is None:
        target_url = request.full_path
    
    # Aktuelle URL mit allen Query-Parametern (außer 'return_url')
    params = []
    for key, values in request.args.lists():
        if key == 'return_url':
            continue
        for value in values:
            if value:  # Leere Werte ausschließen
                params.append((key, value))
    
    # Return-URL bauen
    if params:
        from urllib.parse import urlencode
        return_url = f"{request.path}?{urlencode(params)}"
    else:
        return_url = request.path
    
    # An target_url anhängen
    separator = '&' if '?' in target_url else '?'
    return f"{target_url}{separator}return_url={return_url}"


def get_return_url(default_endpoint=None, **default_kwargs):
    """
    Holt die Return-URL aus der Anfrage oder verwendet Default.
    
    Priorität:
    1. GET-Parameter 'return_url'
    2. POST-Parameter 'return_url'
    3. Default-Endpunkt
    4. Request-Referrer (falls validiert)
    5. Fallback auf Startseite
    
    Args:
        default_endpoint: Flask-Endpunkt für Default-Redirect
        default_kwargs: Argumente für Default-Endpunkt
    
    Returns:
        URL für Redirect
    """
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


def validate_return_url(url):
    """
    Validiert eine Return-URL auf Sicherheit.
    
    Prüft:
    - Maximale Länge (2000 Zeichen)
    - Erlaubte URL-Schemes (leer, http, https)
    - Nur interne Hosts (oder keine Host-Angabe)
    - Syntaktisch gültige URL
    
    KEINE Prüfung auf:
    - URL-Pfad (Detail/Edit/Liste)
    - Modulnamen
    - Routen-Struktur
    
    Args:
        url: Die zu validierende URL
    
    Returns:
        bool: True wenn URL sicher ist
    """
    # 1. Maximale Länge
    if not url or len(url) > 2000:
        return False
    
    # 2. Syntaktisch gültige URL
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    
    # 3. Erlaubte Schemes
    if parsed.scheme and parsed.scheme not in ('', 'http', 'https'):
        return False
    
    # 4. Nur interne Hosts
    if parsed.netloc:
        # Erlaube nur gleichen Host oder keine Host-Angabe
        # request.host enthält ggf. Port, daher einfacher Vergleich
        if parsed.netloc != request.host:
            return False
    
    # 5. Keine offensichtlich gefährlichen Muster
    # (Sehr grundlegende Sicherheit, kein Deep-Parsing)
    dangerous_patterns = [
        r'javascript:',
        r'data:',
        r'vbscript:',
    ]
    
    for pattern in dangerous_patterns:
        if re.search(pattern, url, re.IGNORECASE):
            return False
    
    return True