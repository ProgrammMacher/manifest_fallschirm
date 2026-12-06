"""
Tests für die Navigation-Helper-Funktionen.
"""
import pytest
from unittest.mock import Mock, patch
from urllib.parse import urlencode
from app.helpers.navigation import (
    create_return_url,
    get_return_url,
    validate_return_url
)


class TestNavigationHelpers:
    """Tests für die Navigation Helper."""
    
    def test_create_return_url_without_target(self):
        """Testet create_return_url ohne target_url."""
        mock_request = Mock()
        mock_request.full_path = "/persons/?search=test&page=2"
        mock_request.path = "/persons/"
        mock_request.args.lists.return_value = [
            ('search', ['test']),
            ('page', ['2'])
        ]
        
        with patch('app.helpers.navigation.request', mock_request):
            result = create_return_url()
            
            # Das sollte eine URL mit return_url Parameter zurückgeben
            assert "return_url=" in result
            assert "/persons/" in result
            assert "search=test" in result
            assert "page=2" in result
    
    def test_create_return_url_with_custom_target(self):
        """Testet create_return_url mit benutzerdefinierter target_url."""
        mock_request = Mock()
        mock_request.full_path = "/persons/?search=test"
        mock_request.path = "/persons/"
        mock_request.args.lists.return_value = [('search', ['test'])]
        
        with patch('app.helpers.navigation.request', mock_request):
            result = create_return_url("/persons/detail/123")
            
            assert result.startswith("/persons/detail/123")
            assert "return_url=" in result
    
    def test_get_return_url_from_get_params(self):
        """Testet get_return_url mit GET-Parametern."""
        mock_request = Mock()
        mock_request.args.get.return_value = "/persons/?search=test&page=2"
        mock_request.form = {}
        mock_request.method = "GET"
        mock_request.referrer = None
        
        with patch('app.helpers.navigation.request', mock_request):
            # Mock validate_return_url um True zurückzugeben
            with patch('app.helpers.navigation.validate_return_url', return_value=True):
                result = get_return_url("person.list_persons")
                
                assert result == "/persons/?search=test&page=2"
    
    def test_get_return_url_from_post_params(self):
        """Testet get_return_url mit POST-Parametern."""
        mock_request = Mock()
        mock_request.args.get.return_value = None
        mock_request.form.get.return_value = "/persons/?filter=archived"
        mock_request.method = "POST"
        mock_request.referrer = None
        
        with patch('app.helpers.navigation.request', mock_request):
            # Mock validate_return_url
            with patch('app.helpers.navigation.validate_return_url', return_value=True):
                result = get_return_url("person.list_persons")
                
                assert result == "/persons/?filter=archived"
    
    def test_get_return_url_default_fallback(self):
        """Testet get_return_url mit Default-Fallback."""
        mock_request = Mock()
        mock_request.args.get.return_value = None
        mock_request.form = {}
        mock_request.method = "GET"
        mock_request.referrer = None
        
        with patch('app.helpers.navigation.request', mock_request):
            with patch('app.helpers.navigation.validate_return_url', return_value=False):
                with patch('app.helpers.navigation.url_for') as mock_url_for:
                    mock_url_for.return_value = "/persons/"
                    result = get_return_url("person.list_persons")
                    
                    assert result == "/persons/"
    
    def test_validate_return_url_valid(self):
        """Testet validate_return_url mit gültiger URL."""
        mock_request = Mock()
        mock_request.host = "localhost:5000"
        
        with patch('app.helpers.navigation.request', mock_request):
            # Relative URL
            assert validate_return_url("/persons/?search=test") is True
            
            # Gleicher Host
            assert validate_return_url("http://localhost:5000/persons/") is True
    
    def test_validate_return_url_invalid_external(self):
        """Testet validate_return_url mit externer URL."""
        mock_request = Mock()
        mock_request.host = "localhost:5000"
        
        with patch('app.helpers.navigation.request', mock_request):
            # Externer Host
            assert validate_return_url("http://evil.com/") is False
    
    def test_validate_return_url_invalid_scheme(self):
        """Testet validate_return_url mit ungültigem Scheme."""
        mock_request = Mock()
        mock_request.host = "localhost:5000"
        
        with patch('app.helpers.navigation.request', mock_request):
            # Gefährliches Scheme
            assert validate_return_url("javascript:alert('xss')") is False
    
    def test_validate_return_url_too_long(self):
        """Testet validate_return_url mit zu langer URL."""
        mock_request = Mock()
        mock_request.host = "localhost:5000"
        
        with patch('app.helpers.navigation.request', mock_request):
            # Sehr lange URL (> 2000 Zeichen)
            long_url = "/?" + "a" * 2000
            assert validate_return_url(long_url) is False