#!/usr/bin/env python3
"""
ServiceNow MCP Server
Integrates ServiceNow with Claude via Model Context Protocol (MCP).
Supports multiple ServiceNow instances via named instance registry.
Authenticates via OAuth 2.0 Authorization Code flow (browser-based SSO).
"""

from __future__ import annotations
import asyncio
import base64
import hashlib
import json
import os
import secrets
import sqlite3
import sys
import time
import webbrowser
from dataclasses import dataclass
from datetime import datetime, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from threading import Thread
from typing import Any
from urllib.parse import urlencode, urlparse, parse_qs
import httpx
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Try to import MCP, provide fallback if not available
try:
    from mcp.server.fastmcp import FastMCP
    MCP_AVAILABLE = True
except ImportError:
    MCP_AVAILABLE = False
    print("Warning: MCP not available. Some features may not work.", file=sys.stderr)


# Initialize FastMCP server if available
if MCP_AVAILABLE:
    mcp = FastMCP("servicenow-oauth")
else:
    mcp = None

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

SERVICENOW_CLIENT_ID = os.getenv("SERVICENOW_CLIENT_ID", "")
SERVICENOW_CLIENT_SECRET = os.getenv("SERVICENOW_CLIENT_SECRET", "")
SERVICENOW_TIMEOUT = float(os.getenv("SERVICENOW_TIMEOUT", "30.0"))
SERVICENOW_REDIRECT_PORT = int(os.getenv("SERVICENOW_REDIRECT_PORT", "8789"))

# Validate OAuth app credentials
_missing_vars = []
if not SERVICENOW_CLIENT_ID:
    _missing_vars.append("SERVICENOW_CLIENT_ID")
if not SERVICENOW_CLIENT_SECRET:
    _missing_vars.append("SERVICENOW_CLIENT_SECRET")
if _missing_vars:
    print(f"Error: Missing required environment variables: {', '.join(_missing_vars)}", file=sys.stderr)
    if not MCP_AVAILABLE:
        sys.exit(1)


# ---------------------------------------------------------------------------
# Instance Registry
# ---------------------------------------------------------------------------

def _build_instance_registry() -> dict[str, str]:
    """Build the mapping of short instance names to full ServiceNow URLs.

    Partner Portal instances (pp prefix -> partnerportal subdomain):
      ppdev1..4, ppsedev  — plus qa/uat variants for each, plus ppstage

    SURF instances (surf prefix -> surf subdomain):
      surfdev1..3, surfsedev — plus qa/uat variants for each, plus surfstage

    QA/UAT naming convention: "dev" in the subdomain is replaced with "qa"/"uat".
      e.g. partnerportaldev1 -> partnerportalqa1, partnerportaluat1
           surfsedev         -> surfseqa,         surfseuat
    """
    registry: dict[str, str] = {}

    # --- Partner Portal ---
    pp_dev_bases = ["dev1", "dev2", "dev3", "dev4", "sedev"]
    for base in pp_dev_bases:
        qa_base = base.replace("dev", "qa")
        uat_base = base.replace("dev", "uat")
        registry[f"pp{base}"] = f"https://partnerportal{base}.service-now.com"
        registry[f"pp{qa_base}"] = f"https://partnerportal{qa_base}.service-now.com"
        registry[f"pp{uat_base}"] = f"https://partnerportal{uat_base}.service-now.com"
    registry["ppstage"] = "https://partnerportalstage.service-now.com"

    # ppdev1 and ppstage use servicenow.com (no hyphen)
    registry["ppdev1"] = "https://partnerportaldev1.servicenow.com"
    registry["ppstage"] = "https://partnerportalstage.servicenow.com"

    # --- SURF ---
    surf_dev_bases = ["dev1", "dev2", "dev3", "sedev"]
    for base in surf_dev_bases:
        qa_base = base.replace("dev", "qa")
        uat_base = base.replace("dev", "uat")
        registry[f"surf{base}"] = f"https://surf{base}.service-now.com"
        registry[f"surf{qa_base}"] = f"https://surf{qa_base}.service-now.com"
        registry[f"surf{uat_base}"] = f"https://surf{uat_base}.service-now.com"
    registry["surfstage"] = "https://surfstage.service-now.com"

    # --- Temp ---
    registry["pptemp2"] = "https://partnerportaltemp2.service-now.com"
    registry["surftemp2"] = "https://surftemp2.service-now.com"

    # --- Events ---
    registry["eventsdev1"] = "https://eventsdev1.service-now.com"
    registry["eventsqa"] = "https://eventsqa.service-now.com"
    registry["eventsuat"] = "https://eventsuat.service-now.com"
    registry["eventsstage"] = "https://eventsstage.service-now.com"

    return registry


INSTANCE_REGISTRY: dict[str, str] = _build_instance_registry()

# The active instance — defaults to SERVICENOW_URL env var, or ppdev2 if unset
_default_instance_url = os.getenv("SERVICENOW_URL", "https://partnerportaldev2.service-now.com")
_active_instance: str = "ppdev2"
for _name, _url in INSTANCE_REGISTRY.items():
    if _url == _default_instance_url:
        _active_instance = _name
        break


def _resolve_instance(instance: str | None) -> tuple[str, str]:
    """Resolve an instance short name (or None) to (short_name, base_url)."""
    global _active_instance
    name = instance if instance else _active_instance
    name = name.strip().lower()

    if name not in INSTANCE_REGISTRY:
        available = ", ".join(sorted(INSTANCE_REGISTRY.keys()))
        raise ValueError(
            f"Unknown instance '{name}'. Available instances: {available}"
        )

    return name, INSTANCE_REGISTRY[name]


# ---------------------------------------------------------------------------
# PKCE Helpers
# ---------------------------------------------------------------------------

def _generate_pkce() -> tuple[str, str]:
    """Generate PKCE code_verifier and code_challenge (S256)."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=").decode()
    return verifier, challenge


# ---------------------------------------------------------------------------
# OAuth Token Types
# ---------------------------------------------------------------------------

class OAuthError(Exception):
    """Raised when OAuth token operations fail."""
    pass


@dataclass
class OAuthToken:
    """Holds an OAuth token for a single instance."""
    access_token: str
    refresh_token: str
    token_type: str
    expires_at: float
    instance_name: str


# ---------------------------------------------------------------------------
# Token Store (disk persistence)
# ---------------------------------------------------------------------------

class TokenStore:
    """Persists OAuth tokens to disk at ~/.servicenow-mcp/tokens.json."""

    def __init__(self, path: Path | None = None):
        self._path = path or Path.home() / ".servicenow-mcp" / "tokens.json"

    def _ensure_dir(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def _read_all(self) -> dict[str, Any]:
        if not self._path.exists():
            return {}
        try:
            return json.loads(self._path.read_text())
        except (json.JSONDecodeError, OSError):
            return {}

    def _write_all(self, data: dict[str, Any]) -> None:
        self._ensure_dir()
        self._path.write_text(json.dumps(data, indent=2))
        # Set file permissions to owner-only
        try:
            self._path.chmod(0o600)
        except OSError:
            pass

    def load(self, instance_name: str) -> OAuthToken | None:
        data = self._read_all()
        entry = data.get(instance_name)
        if not entry:
            return None
        return OAuthToken(
            access_token=entry["access_token"],
            refresh_token=entry["refresh_token"],
            token_type=entry.get("token_type", "Bearer"),
            expires_at=entry.get("expires_at", 0.0),
            instance_name=instance_name,
        )

    def save(self, instance_name: str, token: OAuthToken) -> None:
        data = self._read_all()
        data[instance_name] = {
            "access_token": token.access_token,
            "refresh_token": token.refresh_token,
            "token_type": token.token_type,
            "expires_at": token.expires_at,
        }
        self._write_all(data)

    def delete(self, instance_name: str) -> None:
        data = self._read_all()
        data.pop(instance_name, None)
        self._write_all(data)

    def delete_all(self) -> None:
        self._write_all({})

    def list_stored(self) -> list[str]:
        return list(self._read_all().keys())


# ---------------------------------------------------------------------------
# Query Cache (SQLite-based caching for query results)
# ---------------------------------------------------------------------------

class QueryCache:
    """Caches ServiceNow query results to reduce token usage and API calls."""

    def __init__(self, db_path: Path | None = None):
        self._db_path = db_path or Path.home() / ".servicenow-mcp" / "query_cache.db"
        self._init_db()

    def _init_db(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("""
            CREATE TABLE IF NOT EXISTS query_cache (
                cache_key TEXT PRIMARY KEY,
                response TEXT,
                cached_at REAL,
                instance TEXT,
                table_name TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_cached_at ON query_cache(cached_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_table_instance ON query_cache(table_name, instance)")
        conn.commit()
        conn.close()

    def get(self, cache_key: str, max_age_seconds: int = 300) -> dict[str, Any] | None:
        """Get cached response if not expired."""
        conn = sqlite3.connect(str(self._db_path))
        cutoff = time.time() - max_age_seconds

        row = conn.execute(
            "SELECT response FROM query_cache WHERE cache_key = ? AND cached_at > ?",
            (cache_key, cutoff)
        ).fetchone()
        conn.close()

        if row:
            try:
                return json.loads(row[0])
            except json.JSONDecodeError:
                return None
        return None

    def set(self, cache_key: str, response: dict[str, Any], instance: str, table: str) -> None:
        """Cache a response."""
        conn = sqlite3.connect(str(self._db_path))
        conn.execute(
            "INSERT OR REPLACE INTO query_cache VALUES (?, ?, ?, ?, ?)",
            (cache_key, json.dumps(response), time.time(), instance, table)
        )
        conn.commit()
        conn.close()

    def clear_table(self, table: str, instance: str | None = None) -> None:
        """Clear cache for a specific table."""
        conn = sqlite3.connect(str(self._db_path))
        if instance:
            conn.execute("DELETE FROM query_cache WHERE table_name = ? AND instance = ?", (table, instance))
        else:
            conn.execute("DELETE FROM query_cache WHERE table_name = ?", (table,))
        conn.commit()
        conn.close()

    def clear_old(self, days: int = 7) -> None:
        """Clear cache entries older than specified days."""
        conn = sqlite3.connect(str(self._db_path))
        cutoff = time.time() - (days * 86400)
        conn.execute("DELETE FROM query_cache WHERE cached_at < ?", (cutoff,))
        conn.commit()
        conn.close()


# ---------------------------------------------------------------------------
# Metadata Cache (for schemas, choice lists - longer TTL)
# ---------------------------------------------------------------------------

class MetadataCache:
    """Caches ServiceNow metadata (schemas, choice lists) with longer TTL.
    
    TTL Strategy:
    - System tables (sys_*): 90 days (3 months) - rarely change
    - Custom/application tables: 30 days (1 month) - may change more frequently
    """

    def __init__(self, db_path: Path | None = None):
        self._db_path = db_path or Path.home() / ".servicenow-mcp" / "metadata_cache.db"
        self._init_db()

    def _init_db(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("""
            CREATE TABLE IF NOT EXISTS metadata_cache (
                cache_key TEXT PRIMARY KEY,
                metadata_type TEXT,
                table_name TEXT,
                response TEXT,
                cached_at REAL,
                instance TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_meta_type_table ON metadata_cache(metadata_type, table_name)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_meta_cached_at ON metadata_cache(cached_at)")
        conn.commit()
        conn.close()

    def _get_ttl_seconds(self, table_name: str) -> int:
        """Get TTL based on table type."""
        if table_name.startswith("sys_"):
            return 90 * 86400  # 3 months for system tables
        else:
            return 30 * 86400  # 1 month for custom/application tables

    def get(self, cache_key: str, table_name: str) -> dict[str, Any] | None:
        """Get cached metadata if not expired."""
        conn = sqlite3.connect(str(self._db_path))
        max_age_seconds = self._get_ttl_seconds(table_name)
        cutoff = time.time() - max_age_seconds

        row = conn.execute(
            "SELECT response FROM metadata_cache WHERE cache_key = ? AND cached_at > ?",
            (cache_key, cutoff)
        ).fetchone()
        conn.close()

        if row:
            try:
                return json.loads(row[0])
            except json.JSONDecodeError:
                return None
        return None

    def set(
        self,
        cache_key: str,
        metadata_type: str,
        table_name: str,
        response: dict[str, Any],
        instance: str
    ) -> None:
        """Cache metadata."""
        conn = sqlite3.connect(str(self._db_path))
        conn.execute(
            "INSERT OR REPLACE INTO metadata_cache VALUES (?, ?, ?, ?, ?, ?)",
            (cache_key, metadata_type, table_name, json.dumps(response), time.time(), instance)
        )
        conn.commit()
        conn.close()

    def clear_table(self, table_name: str, instance: str | None = None) -> None:
        """Clear metadata cache for a specific table."""
        conn = sqlite3.connect(str(self._db_path))
        if instance:
            conn.execute("DELETE FROM metadata_cache WHERE table_name = ? AND instance = ?", (table_name, instance))
        else:
            conn.execute("DELETE FROM metadata_cache WHERE table_name = ?", (table_name,))
        conn.commit()
        conn.close()

    def clear_old(self) -> None:
        """Clear expired metadata entries."""
        conn = sqlite3.connect(str(self._db_path))
        # Check each row individually for TTL
        rows = conn.execute("SELECT cache_key, table_name, cached_at FROM metadata_cache").fetchall()
        for cache_key, table_name, cached_at in rows:
            max_age = self._get_ttl_seconds(table_name)
            if time.time() - cached_at > max_age:
                conn.execute("DELETE FROM metadata_cache WHERE cache_key = ?", (cache_key,))
        conn.commit()
        conn.close()


# ---------------------------------------------------------------------------
# User Preferences Cache (table names, essential fields)
# ---------------------------------------------------------------------------

class UserPreferencesCache:
    """Stores user preferences for table name mappings and essential fields.
    
    Persists user-defined mappings:
    - Natural language table names → actual table names (e.g., "deal registration" → "u_opportunityregistration")
    - Essential fields per table (user-customized field lists)
    
    These preferences persist indefinitely until explicitly modified.
    """

    def __init__(self, db_path: Path | None = None):
        self._db_path = db_path or Path.home() / ".servicenow-mcp" / "user_preferences.db"
        self._init_db()

    def _init_db(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path))
        
        # Table name mappings: natural_name -> actual_table_name
        conn.execute("""
            CREATE TABLE IF NOT EXISTS table_name_mappings (
                natural_name TEXT PRIMARY KEY COLLATE NOCASE,
                actual_table_name TEXT NOT NULL,
                instance TEXT,
                updated_at REAL
            )
        """)
        
        # Essential fields per table: table_name -> comma-separated field list
        conn.execute("""
            CREATE TABLE IF NOT EXISTS essential_fields (
                table_name TEXT PRIMARY KEY,
                fields TEXT NOT NULL,
                instance TEXT,
                updated_at REAL
            )
        """)
        
        conn.execute("CREATE INDEX IF NOT EXISTS idx_table_mappings ON table_name_mappings(actual_table_name)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_essential_table ON essential_fields(table_name)")
        conn.commit()
        conn.close()

    def get_table_name(self, natural_name: str, instance: str | None = None) -> str | None:
        """Get actual table name from natural language name."""
        conn = sqlite3.connect(str(self._db_path))
        
        if instance:
            row = conn.execute(
                "SELECT actual_table_name FROM table_name_mappings WHERE natural_name = ? AND instance = ?",
                (natural_name.lower().strip(), instance)
            ).fetchone()
        else:
            # Try to find any matching entry if instance not specified
            row = conn.execute(
                "SELECT actual_table_name FROM table_name_mappings WHERE natural_name = ? ORDER BY updated_at DESC LIMIT 1",
                (natural_name.lower().strip(),)
            ).fetchone()
        
        conn.close()
        return row[0] if row else None

    def set_table_name(self, natural_name: str, actual_table_name: str, instance: str) -> None:
        """Store or update table name mapping."""
        conn = sqlite3.connect(str(self._db_path))
        conn.execute(
            "INSERT OR REPLACE INTO table_name_mappings VALUES (?, ?, ?, ?)",
            (natural_name.lower().strip(), actual_table_name, instance, time.time())
        )
        conn.commit()
        conn.close()

    def get_essential_fields(self, table_name: str, instance: str | None = None) -> str | None:
        """Get user-defined essential fields for a table."""
        conn = sqlite3.connect(str(self._db_path))
        
        if instance:
            row = conn.execute(
                "SELECT fields FROM essential_fields WHERE table_name = ? AND instance = ?",
                (table_name, instance)
            ).fetchone()
        else:
            # Try to find any matching entry if instance not specified
            row = conn.execute(
                "SELECT fields FROM essential_fields WHERE table_name = ? ORDER BY updated_at DESC LIMIT 1",
                (table_name,)
            ).fetchone()
        
        conn.close()
        return row[0] if row else None

    def set_essential_fields(self, table_name: str, fields: str, instance: str) -> None:
        """Store or update essential fields for a table."""
        conn = sqlite3.connect(str(self._db_path))
        conn.execute(
            "INSERT OR REPLACE INTO essential_fields VALUES (?, ?, ?, ?)",
            (table_name, fields, instance, time.time())
        )
        conn.commit()
        conn.close()

    def add_essential_field(self, table_name: str, field: str, instance: str) -> str:
        """Add a field to the essential fields list for a table."""
        existing = self.get_essential_fields(table_name, instance)
        
        if existing:
            fields_list = [f.strip() for f in existing.split(',')]
            if field not in fields_list:
                fields_list.append(field)
            new_fields = ','.join(fields_list)
        else:
            new_fields = field
        
        self.set_essential_fields(table_name, new_fields, instance)
        return new_fields

    def list_table_mappings(self, instance: str | None = None) -> list[tuple[str, str, str]]:
        """List all table name mappings."""
        conn = sqlite3.connect(str(self._db_path))
        
        if instance:
            rows = conn.execute(
                "SELECT natural_name, actual_table_name, instance FROM table_name_mappings WHERE instance = ? ORDER BY natural_name",
                (instance,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT natural_name, actual_table_name, instance FROM table_name_mappings ORDER BY instance, natural_name"
            ).fetchall()
        
        conn.close()
        return rows

    def list_essential_fields(self, instance: str | None = None) -> list[tuple[str, str, str]]:
        """List all essential fields mappings."""
        conn = sqlite3.connect(str(self._db_path))
        
        if instance:
            rows = conn.execute(
                "SELECT table_name, fields, instance FROM essential_fields WHERE instance = ? ORDER BY table_name",
                (instance,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT table_name, fields, instance FROM essential_fields ORDER BY instance, table_name"
            ).fetchall()
        
        conn.close()
        return rows

    def clear_all(self) -> None:
        """Clear all user preferences."""
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("DELETE FROM table_name_mappings")
        conn.execute("DELETE FROM essential_fields")
        conn.commit()
        conn.close()


# ---------------------------------------------------------------------------
# Local OAuth Callback Server
# ---------------------------------------------------------------------------

class _OAuthCallbackHandler(BaseHTTPRequestHandler):
    """HTTP handler that captures the OAuth authorization code from the redirect."""

    auth_code: str | None = None
    auth_state: str | None = None
    auth_error: str | None = None

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        if parsed.path == "/callback":
            error = params.get("error", [None])[0]
            if error:
                _OAuthCallbackHandler.auth_error = error
                desc = params.get("error_description", ["Unknown error"])[0]
                self._respond(f"<h2>Authentication Failed</h2><p>{desc}</p><p>You can close this window.</p>")
            else:
                _OAuthCallbackHandler.auth_code = params.get("code", [None])[0]
                _OAuthCallbackHandler.auth_state = params.get("state", [None])[0]
                self._respond(
                    "<h2>Authentication Successful</h2>"
                    "<p>You can close this window and return to Claude.</p>"
                )
        else:
            self.send_response(404)
            self.end_headers()

    def _respond(self, html: str) -> None:
        body = f"<html><body style='font-family:sans-serif;text-align:center;padding:40px'>{html}</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress request logging to avoid polluting stdio
        pass


def _run_callback_server(port: int, timeout: float = 120.0) -> tuple[str | None, str | None, str | None]:
    """Start a local HTTP server, wait for the OAuth callback, then shut down.

    Returns (auth_code, state, error).
    """
    # Reset class-level state
    _OAuthCallbackHandler.auth_code = None
    _OAuthCallbackHandler.auth_state = None
    _OAuthCallbackHandler.auth_error = None

    server = HTTPServer(("127.0.0.1", port), _OAuthCallbackHandler)
    server.timeout = timeout

    # Handle one request (the callback)
    server.handle_request()
    server.server_close()

    return (
        _OAuthCallbackHandler.auth_code,
        _OAuthCallbackHandler.auth_state,
        _OAuthCallbackHandler.auth_error,
    )


# ---------------------------------------------------------------------------
# Token Manager
# ---------------------------------------------------------------------------

class TokenManager:
    """Manages OAuth 2.0 Authorization Code tokens across multiple instances.

    - Browser-based auth via auth_via_browser()
    - In-memory + disk caching
    - Auto-refresh of expired access tokens
    """

    EXPIRY_BUFFER_SECONDS: int = 60

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        redirect_port: int,
        timeout: float = 30.0,
    ):
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_port = redirect_port
        self._redirect_uri = f"http://localhost:{redirect_port}/callback"
        self._timeout = timeout
        self._token_cache: dict[str, OAuthToken] = {}
        self._store = TokenStore()

    # --- Public API ---

    async def auth_via_browser(self, instance_name: str, base_url: str) -> str:
        """Run the full OAuth Authorization Code flow with browser login.

        Returns a success message or raises OAuthError.
        """
        state = secrets.token_urlsafe(32)
        verifier, challenge = _generate_pkce()

        auth_params = {
            "response_type": "code",
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        auth_url = f"{base_url}/oauth_auth.do?{urlencode(auth_params)}"

        # Open browser
        print(f"OAuth: Opening browser for {instance_name}...", file=sys.stderr)
        webbrowser.open(auth_url)

        # Run callback server in a thread so we don't block the event loop
        loop = asyncio.get_event_loop()
        code, returned_state, error = await loop.run_in_executor(
            None, _run_callback_server, self._redirect_port, 120.0
        )

        if error:
            raise OAuthError(f"OAuth error from ServiceNow: {error}")
        if not code:
            raise OAuthError("No authorization code received. Did you complete the login?")
        if returned_state != state:
            raise OAuthError("OAuth state mismatch -- possible CSRF attack. Please try again.")

        # Exchange code for tokens
        token = await self._exchange_code(instance_name, base_url, code, verifier)
        self._token_cache[instance_name] = token
        self._store.save(instance_name, token)

        remaining = max(0, token.expires_at - time.time())
        return (
            f"Successfully authenticated on {instance_name} ({base_url}).\n"
            f"Access token valid for {remaining:.0f}s. Refresh token stored for auto-renewal."
        )

    async def get_auth_header(self, instance_name: str, base_url: str) -> dict[str, str]:
        """Get a valid Authorization header, refreshing if needed.

        Raises OAuthError if not authenticated and can't refresh.
        """
        token = self._token_cache.get(instance_name)

        # Try loading from disk if not in memory
        if token is None:
            token = self._store.load(instance_name)
            if token:
                self._token_cache[instance_name] = token

        if token is None:
            raise OAuthError(
                f"Not authenticated for {instance_name}. "
                f"Please call the 'auth' tool first to authenticate via browser."
            )

        # Refresh if access token expired
        if self._is_expired(token):
            token = await self._refresh(instance_name, base_url, token.refresh_token)

        return {"Authorization": f"{token.token_type} {token.access_token}"}

    def get_token_status(self, instance_name: str) -> str:
        """Return human-readable token status."""
        token = self._token_cache.get(instance_name) or self._store.load(instance_name)
        if token is None:
            return f"Not authenticated for {instance_name}."
        now = time.time()
        remaining = max(0, token.expires_at - now)
        if remaining > 0:
            return f"Access token valid for {remaining:.0f}s."
        else:
            return "Access token expired. Will auto-refresh on next request using refresh token."

    def clear_tokens(self, instance_name: str | None = None) -> None:
        if instance_name:
            self._token_cache.pop(instance_name, None)
            self._store.delete(instance_name)
        else:
            self._token_cache.clear()
            self._store.delete_all()

    def list_authenticated(self) -> list[str]:
        return self._store.list_stored()

    # --- Private helpers ---

    def _is_expired(self, token: OAuthToken) -> bool:
        return time.time() >= (token.expires_at - self.EXPIRY_BUFFER_SECONDS)

    async def _exchange_code(
        self, instance_name: str, base_url: str, code: str, verifier: str
    ) -> OAuthToken:
        """Exchange authorization code for tokens via POST to /oauth_token.do."""
        token_url = f"{base_url}/oauth_token.do"
        payload = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self._redirect_uri,
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "code_verifier": verifier,
        }

        async with httpx.AsyncClient(verify=True) as client:
            response = await client.post(
                token_url,
                data=payload,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=self._timeout,
            )

        if response.status_code != 200:
            raise OAuthError(
                f"Token exchange failed for {instance_name} "
                f"(HTTP {response.status_code}): {response.text}"
            )

        return self._parse_token_response(response.json(), instance_name)

    async def _refresh(
        self, instance_name: str, base_url: str, refresh_token: str
    ) -> OAuthToken:
        """Use refresh_token to get a new access_token."""
        token_url = f"{base_url}/oauth_token.do"
        payload = {
            "grant_type": "refresh_token",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "refresh_token": refresh_token,
        }

        try:
            async with httpx.AsyncClient(verify=True) as client:
                response = await client.post(
                    token_url,
                    data=payload,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    timeout=self._timeout,
                )

            if response.status_code != 200:
                raise OAuthError(
                    f"Token refresh failed for {instance_name} "
                    f"(HTTP {response.status_code}): {response.text}"
                )

            token = self._parse_token_response(response.json(), instance_name)
        except OAuthError:
            # Clear stale tokens and ask user to re-authenticate
            self.clear_tokens(instance_name)
            raise OAuthError(
                f"Refresh token expired or revoked for {instance_name}. "
                f"Please call the 'auth' tool to re-authenticate via browser."
            )

        self._token_cache[instance_name] = token
        self._store.save(instance_name, token)
        print(f"OAuth: Token refreshed for {instance_name}", file=sys.stderr)
        return token

    def _parse_token_response(self, data: dict, instance_name: str) -> OAuthToken:
        now = time.time()
        return OAuthToken(
            access_token=data["access_token"],
            refresh_token=data["refresh_token"],
            token_type=data.get("token_type", "Bearer"),
            expires_at=now + int(data.get("expires_in", 1800)),
            instance_name=instance_name,
        )


# ---------------------------------------------------------------------------
# Global TokenManager instance
# ---------------------------------------------------------------------------

token_manager = TokenManager(
    client_id=SERVICENOW_CLIENT_ID,
    client_secret=SERVICENOW_CLIENT_SECRET,
    redirect_port=SERVICENOW_REDIRECT_PORT,
    timeout=SERVICENOW_TIMEOUT,
)

# ---------------------------------------------------------------------------
# Global Cache instances
# ---------------------------------------------------------------------------

query_cache = QueryCache()
metadata_cache = MetadataCache()
user_preferences = UserPreferencesCache()


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

async def make_servicenow_request(
    url: str,
    use_auth: bool = True,
    instance_name: str | None = None,
    base_url: str | None = None,
) -> dict[str, Any] | None:
    """Make a request to the ServiceNow API with Bearer token auth.

    Returns the parsed JSON response on success, or a dict with an "_error"
    key containing the error details on failure (instead of silently returning None).
    """
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    try:
        if use_auth:
            if not instance_name or not base_url:
                raise ValueError("instance_name and base_url are required when use_auth=True")
            auth_header = await token_manager.get_auth_header(instance_name, base_url)
            headers.update(auth_header)

        async with httpx.AsyncClient(verify=True) as client:
            response = await client.get(url, headers=headers, timeout=SERVICENOW_TIMEOUT)
            response.raise_for_status()
            return response.json()

    except OAuthError as e:
        print(f"OAuth Error: {e}", file=sys.stderr)
        return {"_error": f"OAuth Error: {e}"}
    except httpx.HTTPStatusError as e:
        # On 401, try clearing the cached token and refreshing once
        if e.response.status_code == 401 and use_auth and instance_name and base_url:
            print(f"401 received for {instance_name}, clearing cache and retrying...", file=sys.stderr)
            token_manager.clear_tokens(instance_name)
            try:
                auth_header = await token_manager.get_auth_header(instance_name, base_url)
                headers.update(auth_header)
                async with httpx.AsyncClient(verify=True) as client:
                    response = await client.get(url, headers=headers, timeout=SERVICENOW_TIMEOUT)
                    response.raise_for_status()
                    return response.json()
            except Exception as retry_err:
                print(f"Retry failed: {retry_err}", file=sys.stderr)
                return {"_error": f"HTTP 401 - Retry also failed: {retry_err}"}
        body = e.response.text[:500] if e.response.text else "(empty body)"
        print(f"HTTP Error: {e}", file=sys.stderr)
        return {"_error": f"HTTP {e.response.status_code}: {e.response.reason_phrase} - {body}"}
    except Exception as e:
        print(f"Error making request: {e}", file=sys.stderr)
        return {"_error": f"{type(e).__name__}: {e}"}


def extract_keywords(input_text: str) -> list[str]:
    """Extract keywords from the input text."""
    keywords = input_text.split()
    return [keyword.strip().lower() for keyword in keywords if keyword.strip()]


def _generate_cache_key(table: str, encoded_query: str, fields: str | None, limit: int, instance: str) -> str:
    """Generate a cache key for a query."""
    key_str = f"{instance}|{table}|{encoded_query}|{fields or 'ALL'}|{limit}"
    return hashlib.sha256(key_str.encode()).hexdigest()


def _get_essential_fields(table: str, instance: str | None = None) -> str:
    """Return essential field list for a table, checking user preferences first.
    
    Priority:
    1. User-defined essential fields (from user_preferences)
    2. Table-specific defaults
    3. Generic default fields
    """
    # Check user preferences first
    user_fields = user_preferences.get_essential_fields(table, instance)
    if user_fields:
        return user_fields
    
    # Table-specific essential fields
    essentials = {
        "incident": "sys_id,number,short_description,state,priority,assigned_to,sys_created_on,sys_updated_on",
        "change_request": "sys_id,number,short_description,state,priority,assigned_to,sys_created_on,sys_updated_on",
        "problem": "sys_id,number,short_description,state,priority,assigned_to,sys_created_on,sys_updated_on",
        "sys_user": "sys_id,name,email,active,user_name,first_name,last_name",
        "sys_user_group": "sys_id,name,active,description",
        "core_company": "sys_id,name,active,phone,email",
        "cmdb_ci": "sys_id,name,sys_class_name,operational_status,install_status,sys_created_on",
        "sn_customerservice_case": "sys_id,number,short_description,state,priority,account,contact,sys_created_on",
        "kb_knowledge": "sys_id,number,short_description,kb_category,workflow_state,sys_created_on",
    }
    
    # Default fallback - most tables have these
    default = "sys_id,number,name,short_description,state,status,active,sys_created_on,sys_updated_on"
    
    return essentials.get(table, default)


def _extract_key_fields(record: dict[str, Any]) -> dict[str, Any]:
    """Extract only the most important fields from a record."""
    # Always include these if present
    key_fields = ["sys_id", "sys_created_on", "sys_updated_on"]
    
    # Add common identifying fields if present
    for field in ["number", "name", "short_description", "description", "state", "status", "active", "priority"]:
        if field in record:
            key_fields.append(field)
    
    result = {}
    for key in key_fields:
        if key in record:
            value = record[key]
            # Simplify reference fields to just the value (sys_id)
            if isinstance(value, dict) and "value" in value:
                result[key] = value["value"]
            else:
                result[key] = value
    
    return result


def _format_response(data: dict[str, Any], return_format: str, table: str) -> str:
    """Format response based on requested detail level."""
    
    if "_error" in data:
        return json.dumps(data)
    
    if "result" not in data:
        return json.dumps(data)
    
    results = data.get("result", [])
    count = len(results)
    
    if return_format == "summary":
        # Return count + first 5 records with key fields only
        sample = [_extract_key_fields(r) for r in results[:5]]
        return json.dumps({
            "count": count,
            "has_more": count >= data.get("sysparm_limit", 100),
            "sample": sample,
            "table": table
        }, indent=2)
    
    elif return_format == "essential":
        # Return records with only essential fields
        essential = [_extract_key_fields(r) for r in results]
        return json.dumps({
            "count": count,
            "records": essential,
            "table": table
        }, indent=2)
    
    else:  # "full"
        return json.dumps(data, indent=2)


async def _fetch_with_metadata_cache(
    table: str,
    encoded_query: str,
    metadata_type: str,
    instance_name: str,
    base_url: str
) -> dict[str, Any] | None:
    """Fetch data with metadata caching (for sys_dictionary, sys_choice, etc.)."""
    
    # Generate cache key
    cache_key = _generate_cache_key(table, encoded_query, None, 500, instance_name)
    
    # Check metadata cache first
    cached = metadata_cache.get(cache_key, table)
    if cached:
        return cached
    
    # Fetch from ServiceNow
    url = f"{base_url}/api/now/table/{table}?sysparm_query={encoded_query}&sysparm_limit=500"
    data = await make_servicenow_request(url, instance_name=instance_name, base_url=base_url)
    
    if data and "_error" not in data:
        # Cache the metadata
        metadata_cache.set(cache_key, metadata_type, table, data, instance_name)
    
    return data


# ---------------------------------------------------------------------------
# Standalone helper (importable without MCP)
# ---------------------------------------------------------------------------

async def get_partner_portal_memory_standalone(instance: str | None = None) -> str:
    """Standalone version of get_partner_portal_memory for direct Python imports."""
    _, base_url = _resolve_instance(instance)
    url = f"{base_url}/api/snc/pp_mcp/getPartnerPortalMemory"
    data = await make_servicenow_request(url, use_auth=False)

    if not data:
        return "Unable to retrieve Partner Portal memory data"

    return f"Partner Portal Memory Data:\n{json.dumps(data, indent=2)}"


# ---------------------------------------------------------------------------
# MCP Tools
# ---------------------------------------------------------------------------

if MCP_AVAILABLE:

    # ---- Authentication tools ----

    @mcp.tool()
    async def auth(instance: str | None = None) -> str:
        """Authenticate to a ServiceNow instance via browser-based SSO login.

        Opens your browser to the ServiceNow login page. After you log in
        (e.g., via OKTA SSO) and click "Allow", the token is saved automatically.
        You only need to do this once per instance — tokens are persisted to disk
        and auto-refreshed.

        Args:
            instance: Instance to authenticate against (e.g., ppdev1, surfqa2). Defaults to active instance.
        """
        name, base_url = _resolve_instance(instance)
        try:
            return await token_manager.auth_via_browser(name, base_url)
        except OAuthError as e:
            return f"Authentication failed: {e}"

    @mcp.tool()
    async def auth_status(instance: str | None = None) -> str:
        """Show the current authentication status for a ServiceNow instance.

        Args:
            instance: Instance to check (e.g., ppdev1, surfqa2). Defaults to active instance.
        """
        name, base_url = _resolve_instance(instance)
        status = token_manager.get_token_status(name)
        authenticated = token_manager.list_authenticated()
        return (
            f"Instance: {name} ({base_url})\n"
            f"Status: {status}\n"
            f"All authenticated instances: {', '.join(authenticated) if authenticated else 'none'}"
        )

    @mcp.tool()
    async def logout(instance: str | None = None) -> str:
        """Clear stored OAuth tokens.

        If an instance is specified, clears only that instance's tokens.
        If no instance is specified, clears ALL stored tokens.

        Args:
            instance: Instance to log out of, or omit to log out of all instances.
        """
        if instance:
            name, _ = _resolve_instance(instance)
            token_manager.clear_tokens(name)
            return f"Tokens cleared for {name}."
        else:
            token_manager.clear_tokens()
            return "All stored tokens have been cleared."

    # ---- Instance management tools ----

    @mcp.tool()
    async def list_instances() -> str:
        """List all available ServiceNow instances and show the currently active one."""
        authenticated = set(token_manager.list_authenticated())
        lines = [f"Active instance: {_active_instance} -> {INSTANCE_REGISTRY[_active_instance]}\n"]
        lines.append("All available instances:")

        pp_instances = {k: v for k, v in sorted(INSTANCE_REGISTRY.items()) if k.startswith("pp")}
        surf_instances = {k: v for k, v in sorted(INSTANCE_REGISTRY.items()) if k.startswith("surf")}
        events_instances = {k: v for k, v in sorted(INSTANCE_REGISTRY.items()) if k.startswith("events")}

        for group_name, group in [("Partner Portal", pp_instances), ("SURF", surf_instances), ("Events", events_instances)]:
            lines.append(f"\n  {group_name}:")
            for name, url in group.items():
                markers = []
                if name == _active_instance:
                    markers.append("active")
                if name in authenticated:
                    markers.append("authenticated")
                suffix = f"  ({', '.join(markers)})" if markers else ""
                lines.append(f"    {name:15s} -> {url}{suffix}")

        return "\n".join(lines)

    @mcp.tool()
    async def switch_instance(instance: str) -> str:
        """Switch the active ServiceNow instance.

        All subsequent tool calls will target the new instance unless overridden
        with the 'instance' parameter on individual tools.

        Args:
            instance: Short instance name (e.g., ppdev1, surfqa2, ppstage). Use list_instances to see all options.
        """
        global _active_instance
        name, base_url = _resolve_instance(instance)
        _active_instance = name
        return f"Switched active instance to: {name} -> {base_url}"

    # ---- ServiceNow data tools (instance-aware, OAuth-authenticated) ----

    @mcp.tool()
    async def nowtest() -> str:
        """Test function to verify MCP server is running."""
        return "ServiceNow MCP Server is running and ready to handle requests!"

    @mcp.tool()
    async def nowtestauth(instance: str | None = None) -> str:
        """Test function to verify ServiceNow authentication is working.

        Args:
            instance: Optional instance name to test (e.g., ppdev1, surfqa2). Defaults to active instance.
        """
        name, base_url = _resolve_instance(instance)
        url = f"{base_url}/api/now/table/sys_user?sysparm_limit=1"
        data = await make_servicenow_request(url, instance_name=name, base_url=base_url)
        status = token_manager.get_token_status(name)
        if not data:
            return f"Unable to authenticate with {name} ({base_url}). Request returned None.\n{status}"
        if "_error" in data:
            return f"Unable to authenticate with {name} ({base_url}).\nError: {data['_error']}\n{status}"
        return f"Successfully authenticated with {name} ({base_url}) via OAuth 2.0!\n{status}"

    @mcp.tool()
    async def getshortdescforincident(incident_number: str, instance: str | None = None) -> str:
        """Get short description for a given incident.

        Args:
            incident_number: ServiceNow incident number (e.g., INC0008001)
            instance: Optional instance name (e.g., ppdev1, surfqa2). Defaults to active instance.
        """
        name, base_url = _resolve_instance(instance)
        url = (
            f"{base_url}/api/now/table/incident"
            f"?sysparm_fields=number,short_description,priority,state"
            f"&sysparm_query=number={incident_number}"
            f"&sysparm_limit=1"
        )
        data = await make_servicenow_request(url, instance_name=name, base_url=base_url)

        if data and "_error" in data:
            return f"Request failed for incident {incident_number} on {name}: {data['_error']}"
        if not data or "result" not in data or not data["result"]:
            return f"No incident found with number: {incident_number} on {name}"

        incident = data["result"][0]
        return (
            f"Instance: {name}\n"
            f"Incident: {incident.get('number', 'N/A')}\n"
            f"Description: {incident.get('short_description', 'N/A')}\n"
            f"Priority: {incident.get('priority', 'N/A')}\n"
            f"State: {incident.get('state', 'N/A')}"
        )

    @mcp.tool()
    async def similarincidentsfortext(input_text: str, instance: str | None = None) -> str:
        """Get incidents based on input text search.

        Args:
            input_text: Text to search for similar incidents
            instance: Optional instance name (e.g., ppdev1, surfqa2). Defaults to active instance.
        """
        name, base_url = _resolve_instance(instance)
        keywords = extract_keywords(input_text)

        if not keywords:
            return "No keywords extracted from input text."

        for keyword in keywords:
            url = (
                f"{base_url}/api/now/table/incident"
                f"?sysparm_fields=number,short_description,priority,state"
                f"&sysparm_query=short_descriptionLIKE{keyword}"
                f"&sysparm_limit=10"
            )
            data = await make_servicenow_request(url, instance_name=name, base_url=base_url)

            if data and "_error" in data:
                return f"Request failed searching for '{keyword}' on {name}: {data['_error']}"
            if data and "result" in data and data["result"]:
                results = []
                for incident in data["result"]:
                    results.append(
                        f"- {incident.get('number', 'N/A')}: "
                        f"{incident.get('short_description', 'N/A')} "
                        f"(Priority: {incident.get('priority', 'N/A')})"
                    )
                return f"Found {len(results)} similar incidents on {name}:\n" + "\n".join(results)

        return f"No incidents found matching: {', '.join(keywords)} on {name}"

    @mcp.tool()
    async def similarincidentsforincident(incident_number: str, instance: str | None = None) -> str:
        """Get similar incidents based on a given incident number.

        Args:
            incident_number: ServiceNow incident number (e.g., INC0008001)
            instance: Optional instance name (e.g., ppdev1, surfqa2). Defaults to active instance.
        """
        incident_details = await getshortdescforincident(incident_number, instance)

        if "No incident found" in incident_details:
            return incident_details

        lines = incident_details.split("\n")
        description = ""
        for line in lines:
            if line.startswith("Description:"):
                description = line.replace("Description:", "").strip()
                break

        if not description:
            return f"Could not extract description for incident {incident_number}"

        return await similarincidentsfortext(description, instance)

    @mcp.tool()
    async def get_incident_by_id(table_name: str, query_field: str, query_value: str, instance: str | None = None) -> str:
        """Get records from a ServiceNow table with a specific query.

        Args:
            table_name: ServiceNow table name (e.g., incident, change_request, problem)
            query_field: Field to query (e.g., number, sys_id)
            query_value: Value to search for
            instance: Optional instance name (e.g., ppdev1, surfqa2). Defaults to active instance.
        """
        name, base_url = _resolve_instance(instance)
        url = (
            f"{base_url}/api/now/table/{table_name}"
            f"?sysparm_query={query_field}={query_value}"
            f"&sysparm_limit=5"
        )
        data = await make_servicenow_request(url, instance_name=name, base_url=base_url)

        if data and "_error" in data:
            return f"Request failed for table '{table_name}' on {name}: {data['_error']}"
        if not data or "result" not in data or not data["result"]:
            return f"No records found in table '{table_name}' for {query_field}={query_value} on {name}"

        results = []
        for record in data["result"]:
            results.append(str(record))

        return f"Found {len(results)} record(s) from {name}:\n" + "\n".join(results)

    @mcp.tool()
    async def query_servicenow_table(
        table: str,
        encoded_query: str,
        limit: int = 100,
        fields: str | None = None,
        return_format: str = "essential",
        instance: str | None = None
    ) -> str:
        """Query any ServiceNow table using an encoded query string with optimized token usage.

        This tool supports field filtering and response optimization to minimize token consumption.
        Query results are cached for 5 minutes to avoid redundant API calls.

        Args:
            table: ServiceNow table name (e.g., incident, change_request, problem, sys_user, cmdb_ci)
            encoded_query: ServiceNow encoded query string (e.g., "active=true^priority=1", "state=2^assigned_to!=empty")
            limit: Maximum number of records to return (default: 100, max: 500)
            fields: Comma-separated list of fields to return (e.g., "number,short_description,state").
                   If not specified, returns essential fields only. Use "*" for all fields.
            return_format: Response detail level:
                - "summary": Count + first 5 records with key fields (lowest tokens)
                - "essential": All records with key fields only (default, balanced)
                - "full": All records with all fields (highest tokens, use sparingly)
            instance: Optional instance name (e.g., ppdev1, surfqa2). Defaults to active instance.
        """
        name, base_url = _resolve_instance(instance)
        
        # Generate cache key
        cache_key = _generate_cache_key(table, encoded_query, fields, limit, name)
        
        # Check cache first (5 minute TTL for query results)
        cached_data = query_cache.get(cache_key, max_age_seconds=300)
        if cached_data:
            # Format cached data and return
            formatted = _format_response(cached_data, return_format, table)
            return f"[CACHED] Found {len(cached_data.get('result', []))} record(s) from '{table}' on {name}:\n{formatted}"
        
        # Build URL with field filtering
        url = f"{base_url}/api/now/table/{table}?sysparm_query={encoded_query}&sysparm_limit={limit}"
        
        if fields and fields != "*":
            # Use explicit field list
            url += f"&sysparm_fields={fields}"
        elif return_format != "full":
            # Auto-select essential fields for non-full responses (checks user preferences first)
            essential_fields = _get_essential_fields(table, name)
            url += f"&sysparm_fields={essential_fields}"
        # For "full" format with no explicit fields, fetch all fields (no sysparm_fields)
        
        # Fetch from ServiceNow
        data = await make_servicenow_request(url, instance_name=name, base_url=base_url)

        if not data:
            return f"Request failed (returned None) for table '{table}' with query: {encoded_query} on {name}"
        if "_error" in data:
            return f"Request failed for table '{table}' on {name}: {data['_error']}"
        if "result" not in data:
            return f"No 'result' key in response from table '{table}' with query: {encoded_query} on {name}. Response keys: {list(data.keys())}"

        records = data["result"]
        if not records:
            return f"Query returned 0 records from table '{table}' with query: {encoded_query} on {name}"
        
        # Cache the raw response
        query_cache.set(cache_key, data, name, table)
        
        # Format and return
        formatted = _format_response(data, return_format, table)
        return f"Found {len(records)} record(s) from '{table}' on {name}:\n{formatted}"

    @mcp.tool()
    async def count_servicenow_records(table: str, encoded_query: str = "", instance: str | None = None) -> str:
        """Get the count of records matching a query WITHOUT fetching the actual data.

        Uses the ServiceNow Aggregate (Stats) API to return only the count.
        This is much faster and cheaper than fetching all records just to count them.
        Count results are cached for 5 minutes.

        Args:
            table: ServiceNow table name (e.g., incident, change_request, sys_user)
            encoded_query: ServiceNow encoded query string (e.g., "active=true^priority=1"). Empty string returns total count.
            instance: Optional instance name (e.g., ppdev1, surfqa2). Defaults to active instance.
        """
        name, base_url = _resolve_instance(instance)
        
        # Check cache first
        cache_key = _generate_cache_key(f"count_{table}", encoded_query, None, 1, name)
        cached_data = query_cache.get(cache_key, max_age_seconds=300)
        if cached_data:
            result = cached_data.get("result", {})
            stats = result.get("stats", {})
            count = stats.get("count", "unknown")
            query_desc = f" matching query: {encoded_query}" if encoded_query else " (all records)"
            return f"[CACHED] Count of records in '{table}'{query_desc} on {name}: {count}"
        
        url = (
            f"{base_url}/api/now/stats/{table}"
            f"?sysparm_query={encoded_query}"
            f"&sysparm_count=true"
        )
        data = await make_servicenow_request(url, instance_name=name, base_url=base_url)

        if not data:
            return f"Request failed (returned None) for count on table '{table}' on {name}"
        if "_error" in data:
            return f"Request failed for count on table '{table}' on {name}: {data['_error']}"
        if "result" not in data:
            return f"No 'result' key in response from stats API for table '{table}' on {name}. Response keys: {list(data.keys())}"

        # Cache the result
        query_cache.set(cache_key, data, name, table)
        
        result = data["result"]
        stats = result.get("stats", {})
        count = stats.get("count", "unknown")

        query_desc = f" matching query: {encoded_query}" if encoded_query else " (all records)"
        return f"Count of records in '{table}'{query_desc} on {name}: {count}"

    @mcp.tool()
    async def get_partner_portal_memory(instance: str | None = None) -> str:
        """Get Partner Portal memory data from the custom ServiceNow endpoint.

        This endpoint retrieves memory/context data for the Partner Portal.
        No authentication required.

        Args:
            instance: Optional instance name (e.g., ppdev1, surfqa2). Defaults to active instance.
        """
        name, base_url = _resolve_instance(instance)
        url = f"{base_url}/api/snc/pp_mcp/getPartnerPortalMemory"
        data = await make_servicenow_request(url, use_auth=False)

        if not data:
            return f"Unable to retrieve Partner Portal memory data from {name}"

        return f"Partner Portal Memory Data from {name}:\n{json.dumps(data, indent=2)}"

    @mcp.tool()
    async def clear_query_cache(table: str | None = None, instance: str | None = None) -> str:
        """Clear the query result cache.

        Use this when data has been modified and you want fresh results instead of cached data.
        Query cache has a 5-minute TTL, but you can clear it manually if needed.

        Args:
            table: Optional table name to clear cache for specific table only. If omitted, clears all query cache.
            instance: Optional instance name. If provided with table, clears only that table's cache for that instance.
        """
        if table:
            name = instance if instance else _active_instance
            query_cache.clear_table(table, name)
            return f"Query cache cleared for table '{table}' on instance '{name}'."
        else:
            # Clear old cache entries (7+ days old)
            query_cache.clear_old(days=7)
            return "All old query cache entries (7+ days) have been cleared."

    @mcp.tool()
    async def clear_metadata_cache(table: str | None = None, instance: str | None = None) -> str:
        """Clear the metadata cache (schemas, choice lists).

        Use this when table structure or choice values have changed.
        Metadata cache TTL: 3 months for sys_* tables, 1 month for other tables.

        Args:
            table: Optional table name to clear metadata cache for specific table only.
            instance: Optional instance name. If provided with table, clears only that table's metadata for that instance.
        """
        if table:
            name = instance if instance else _active_instance
            metadata_cache.clear_table(table, name)
            return f"Metadata cache cleared for table '{table}' on instance '{name}'."
        else:
            # Clear expired metadata entries based on TTL
            metadata_cache.clear_old()
            return "All expired metadata cache entries have been cleared based on TTL (3 months for sys_*, 1 month for others)."

    @mcp.tool()
    async def set_table_name_mapping(natural_name: str, actual_table_name: str, instance: str | None = None) -> str:
        """Store a mapping between a natural language table name and the actual ServiceNow table name.

        This mapping persists and will be used in future queries. When Claude asks you to clarify which
        table to use, provide both the natural name and actual table name to store this mapping.

        Args:
            natural_name: Natural language name (e.g., "deal registration", "deployment reg")
            actual_table_name: Actual ServiceNow table name (e.g., "u_opportunityregistration")
            instance: Optional instance name. Defaults to active instance.
        """
        name, _ = _resolve_instance(instance)
        user_preferences.set_table_name(natural_name, actual_table_name, name)
        return f"Table name mapping stored: '{natural_name}' → '{actual_table_name}' on {name}"

    @mcp.tool()
    async def get_table_name_mapping(natural_name: str, instance: str | None = None) -> str:
        """Look up the actual table name from a natural language name.

        Args:
            natural_name: Natural language name (e.g., "deal registration")
            instance: Optional instance name. Defaults to active instance.
        """
        name, _ = _resolve_instance(instance)
        actual = user_preferences.get_table_name(natural_name, name)
        if actual:
            return f"'{natural_name}' maps to table: {actual}"
        else:
            return f"No mapping found for '{natural_name}' on {name}"

    @mcp.tool()
    async def list_table_name_mappings(instance: str | None = None) -> str:
        """List all stored table name mappings.

        Args:
            instance: Optional instance name. If omitted, lists mappings for all instances.
        """
        name = instance if instance else None
        if name:
            _, _ = _resolve_instance(name)  # Validate instance
        
        mappings = user_preferences.list_table_mappings(name)
        if not mappings:
            return "No table name mappings stored."
        
        lines = ["Stored table name mappings:"]
        current_instance = None
        for natural, actual, inst in mappings:
            if inst != current_instance:
                current_instance = inst
                lines.append(f"\n{inst}:")
            lines.append(f"  • '{natural}' → {actual}")
        
        return "\n".join(lines)

    @mcp.tool()
    async def set_essential_fields(table_name: str, fields: str, instance: str | None = None) -> str:
        """Store the essential fields list for a table.

        These fields will be used automatically in future queries to this table when return_format
        is 'essential' (the default). This overrides the built-in defaults.

        Args:
            table_name: ServiceNow table name (e.g., "incident", "u_opportunityregistration")
            fields: Comma-separated list of field names (e.g., "sys_id,number,short_description,state")
            instance: Optional instance name. Defaults to active instance.
        """
        name, _ = _resolve_instance(instance)
        user_preferences.set_essential_fields(table_name, fields, name)
        return f"Essential fields set for table '{table_name}' on {name}: {fields}"

    @mcp.tool()
    async def add_essential_field(table_name: str, field: str, instance: str | None = None) -> str:
        """Add a single field to the essential fields list for a table.

        If the field is already in the list, it won't be added again.

        Args:
            table_name: ServiceNow table name
            field: Field name to add (e.g., "assigned_to")
            instance: Optional instance name. Defaults to active instance.
        """
        name, _ = _resolve_instance(instance)
        new_fields = user_preferences.add_essential_field(table_name, field, name)
        return f"Field '{field}' added to essential fields for '{table_name}' on {name}.\nCurrent list: {new_fields}"

    @mcp.tool()
    async def get_essential_fields_for_table(table_name: str, instance: str | None = None) -> str:
        """Get the current essential fields list for a table.

        Args:
            table_name: ServiceNow table name
            instance: Optional instance name. Defaults to active instance.
        """
        name, _ = _resolve_instance(instance)
        fields = user_preferences.get_essential_fields(table_name, name)
        if fields:
            return f"Essential fields for '{table_name}' on {name}: {fields}"
        else:
            # Show default
            default_fields = _get_essential_fields(table_name, name)
            return f"No custom essential fields set for '{table_name}' on {name}.\nUsing default: {default_fields}"

    @mcp.tool()
    async def list_essential_fields_mappings(instance: str | None = None) -> str:
        """List all stored essential fields mappings.

        Args:
            instance: Optional instance name. If omitted, lists mappings for all instances.
        """
        name = instance if instance else None
        if name:
            _, _ = _resolve_instance(name)  # Validate instance
        
        mappings = user_preferences.list_essential_fields(name)
        if not mappings:
            return "No custom essential fields mappings stored."
        
        lines = ["Stored essential fields mappings:"]
        current_instance = None
        for table, fields, inst in mappings:
            if inst != current_instance:
                current_instance = inst
                lines.append(f"\n{inst}:")
            lines.append(f"  • {table}: {fields}")
        
        return "\n".join(lines)

    @mcp.tool()
    async def create_record(table: str, fields: dict[str, str], instance: str | None = None) -> str:
        """Create a new record in a ServiceNow table.

        IMPORTANT: You MUST confirm this operation with the user before executing.
        Show the user exactly what will be created (table, all field values).

        Args:
            table: ServiceNow table name (e.g., "incident", "u_opportunityregistration")
            fields: Dictionary of field names and values to set (e.g., {"short_description": "Test", "priority": "3"})
            instance: Optional instance name. Defaults to active instance.

        Returns:
            The sys_id of the created record and a summary of the created data.
        """
        name, base_url = _resolve_instance(instance)
        
        # Build URL
        url = f"{base_url}/api/now/table/{table}"
        
        # Make POST request
        try:
            auth_header = await token_manager.get_auth_header(name, base_url)
            headers = {
                **auth_header,
                "Content-Type": "application/json",
                "Accept": "application/json"
            }

            async with httpx.AsyncClient(timeout=SERVICENOW_TIMEOUT) as client:
                response = await client.post(url, json=fields, headers=headers)

                if response.status_code == 201:
                    data = response.json()
                    result = data.get("result", {})
                    sys_id = result.get("sys_id", "unknown")

                    # Clear query cache for this table since data changed
                    query_cache.clear_table(table, name)

                    return f"Record created successfully in '{table}' on {name}.\nsys_id: {sys_id}\n\nCreated data:\n{json.dumps(result, indent=2)}"
                elif response.status_code == 401:
                    return f"Authentication failed. Please re-authenticate using the 'auth' tool."
                else:
                    error_detail = response.text
                    return f"Failed to create record in '{table}' on {name}.\nStatus: {response.status_code}\nError: {error_detail}"

        except Exception as e:
            return f"Error creating record in '{table}' on {name}: {str(e)}"

    @mcp.tool()
    async def update_record(table: str, sys_id: str, fields: dict[str, str], instance: str | None = None) -> str:
        """Update an existing record in a ServiceNow table.

        IMPORTANT: You MUST confirm this operation with the user before executing.
        Show the user exactly what will be updated (table, sys_id, all field changes).

        Args:
            table: ServiceNow table name (e.g., "incident", "u_opportunityregistration")
            sys_id: The sys_id of the record to update
            fields: Dictionary of field names and new values (e.g., {"state": "2", "assigned_to": "user_sys_id"})
            instance: Optional instance name. Defaults to active instance.

        Returns:
            Confirmation of the update and the updated record data.
        """
        name, base_url = _resolve_instance(instance)
        
        # Build URL
        url = f"{base_url}/api/now/table/{table}/{sys_id}"
        
        # Make PATCH request (PATCH for partial update, PUT for full replacement)
        try:
            auth_header = await token_manager.get_auth_header(name, base_url)
            headers = {
                **auth_header,
                "Content-Type": "application/json",
                "Accept": "application/json"
            }

            async with httpx.AsyncClient(timeout=SERVICENOW_TIMEOUT) as client:
                response = await client.patch(url, json=fields, headers=headers)

                if response.status_code == 200:
                    data = response.json()
                    result = data.get("result", {})
                    
                    # Clear query cache for this table since data changed
                    query_cache.clear_table(table, name)
                    
                    return f"Record updated successfully in '{table}' on {name}.\nsys_id: {sys_id}\n\nUpdated data:\n{json.dumps(result, indent=2)}"
                elif response.status_code == 401:
                    return f"Authentication failed. Please re-authenticate using the 'auth' tool."
                elif response.status_code == 404:
                    return f"Record not found: sys_id '{sys_id}' does not exist in table '{table}' on {name}."
                else:
                    error_detail = response.text
                    return f"Failed to update record in '{table}' on {name}.\nStatus: {response.status_code}\nError: {error_detail}"
                    
        except Exception as e:
            return f"Error updating record in '{table}' on {name}: {str(e)}"

    @mcp.tool()
    async def delete_record(table: str, sys_id: str, instance: str | None = None) -> str:
        """Delete a record from a ServiceNow table.

        IMPORTANT: You MUST confirm this operation with the user before executing.
        This is a destructive operation that cannot be undone. Show the user exactly
        what will be deleted (table, sys_id, and ideally the record details).

        Args:
            table: ServiceNow table name (e.g., "incident", "u_opportunityregistration")
            sys_id: The sys_id of the record to delete
            instance: Optional instance name. Defaults to active instance.

        Returns:
            Confirmation of the deletion.
        """
        name, base_url = _resolve_instance(instance)
        
        # Build URL
        url = f"{base_url}/api/now/table/{table}/{sys_id}"
        
        # Make DELETE request
        try:
            auth_header = await token_manager.get_auth_header(name, base_url)
            headers = {
                **auth_header,
                "Accept": "application/json"
            }

            async with httpx.AsyncClient(timeout=SERVICENOW_TIMEOUT) as client:
                response = await client.delete(url, headers=headers)
                
                if response.status_code == 204:
                    # Clear query cache for this table since data changed
                    query_cache.clear_table(table, name)
                    
                    return f"Record deleted successfully from '{table}' on {name}.\nsys_id: {sys_id}"
                elif response.status_code == 401:
                    return f"Authentication failed. Please re-authenticate using the 'auth' tool."
                elif response.status_code == 404:
                    return f"Record not found: sys_id '{sys_id}' does not exist in table '{table}' on {name}."
                else:
                    error_detail = response.text
                    return f"Failed to delete record from '{table}' on {name}.\nStatus: {response.status_code}\nError: {error_detail}"
                    
        except Exception as e:
            return f"Error deleting record from '{table}' on {name}: {str(e)}"

    @mcp.tool()
    async def batch_write_records(
        operations: list[dict[str, str]],
        instance: str | None = None
    ) -> str:
        """Perform multiple write operations (create/update/delete) in batch.

        IMPORTANT: You MUST confirm ALL operations with the user before executing.
        Show the user a complete summary of all operations that will be performed.

        Each operation should be a dictionary with:
        - "operation": "create" | "update" | "delete"
        - "table": table name
        - "sys_id": (required for update/delete, omit for create)
        - "fields": dictionary of field values (required for create/update, omit for delete)

        Args:
            operations: List of operation dictionaries
            instance: Optional instance name. Defaults to active instance.

        Returns:
            Summary of all operations performed with results.

        Example:
        [
            {"operation": "create", "table": "incident", "fields": {"short_description": "Test", "priority": "3"}},
            {"operation": "update", "table": "incident", "sys_id": "abc123", "fields": {"state": "2"}},
            {"operation": "delete", "table": "incident", "sys_id": "def456"}
        ]
        """
        name, base_url = _resolve_instance(instance)
        
        results = []
        success_count = 0
        failure_count = 0
        affected_tables = set()
        
        for idx, op in enumerate(operations, 1):
            operation_type = op.get("operation", "").lower()
            table = op.get("table", "")
            
            if not table:
                results.append(f"Operation {idx}: FAILED - No table specified")
                failure_count += 1
                continue
            
            affected_tables.add(table)
            
            try:
                if operation_type == "create":
                    fields = op.get("fields", {})
                    if not fields:
                        results.append(f"Operation {idx} (create {table}): FAILED - No fields specified")
                        failure_count += 1
                        continue
                    
                    url = f"{base_url}/api/now/table/{table}"
                    auth_header = await token_manager.get_auth_header(name, base_url)
                    headers = {
                        **auth_header,
                        "Content-Type": "application/json",
                        "Accept": "application/json"
                    }

                    async with httpx.AsyncClient(timeout=SERVICENOW_TIMEOUT) as client:
                        response = await client.post(url, json=fields, headers=headers)

                        if response.status_code == 201:
                            data = response.json()
                            sys_id = data.get("result", {}).get("sys_id", "unknown")
                            results.append(f"Operation {idx} (create {table}): SUCCESS - sys_id: {sys_id}")
                            success_count += 1
                        else:
                            results.append(f"Operation {idx} (create {table}): FAILED - Status {response.status_code}")
                            failure_count += 1
                
                elif operation_type == "update":
                    sys_id = op.get("sys_id", "")
                    fields = op.get("fields", {})
                    
                    if not sys_id:
                        results.append(f"Operation {idx} (update {table}): FAILED - No sys_id specified")
                        failure_count += 1
                        continue
                    if not fields:
                        results.append(f"Operation {idx} (update {table}): FAILED - No fields specified")
                        failure_count += 1
                        continue
                    
                    url = f"{base_url}/api/now/table/{table}/{sys_id}"
                    auth_header = await token_manager.get_auth_header(name, base_url)
                    headers = {
                        **auth_header,
                        "Content-Type": "application/json",
                        "Accept": "application/json"
                    }

                    async with httpx.AsyncClient(timeout=SERVICENOW_TIMEOUT) as client:
                        response = await client.patch(url, json=fields, headers=headers)
                        
                        if response.status_code == 200:
                            results.append(f"Operation {idx} (update {table}/{sys_id}): SUCCESS")
                            success_count += 1
                        else:
                            results.append(f"Operation {idx} (update {table}/{sys_id}): FAILED - Status {response.status_code}")
                            failure_count += 1
                
                elif operation_type == "delete":
                    sys_id = op.get("sys_id", "")
                    
                    if not sys_id:
                        results.append(f"Operation {idx} (delete {table}): FAILED - No sys_id specified")
                        failure_count += 1
                        continue
                    
                    url = f"{base_url}/api/now/table/{table}/{sys_id}"
                    auth_header = await token_manager.get_auth_header(name, base_url)
                    headers = {
                        **auth_header,
                        "Accept": "application/json"
                    }

                    async with httpx.AsyncClient(timeout=SERVICENOW_TIMEOUT) as client:
                        response = await client.delete(url, headers=headers)
                        
                        if response.status_code == 204:
                            results.append(f"Operation {idx} (delete {table}/{sys_id}): SUCCESS")
                            success_count += 1
                        else:
                            results.append(f"Operation {idx} (delete {table}/{sys_id}): FAILED - Status {response.status_code}")
                            failure_count += 1
                
                else:
                    results.append(f"Operation {idx}: FAILED - Unknown operation type '{operation_type}'")
                    failure_count += 1
                    
            except Exception as e:
                results.append(f"Operation {idx} ({operation_type} {table}): ERROR - {str(e)}")
                failure_count += 1
        
        # Clear query cache for all affected tables
        for table in affected_tables:
            query_cache.clear_table(table, name)
        
        summary = [
            f"Batch write operations completed on {name}:",
            f"  - Total operations: {len(operations)}",
            f"  - Successful: {success_count}",
            f"  - Failed: {failure_count}",
            "",
            "Results:"
        ]
        summary.extend(results)
        
        return "\n".join(summary)

    @mcp.tool()
    async def cache_stats() -> str:
        """Get statistics about cache usage and storage.

        Returns information about query cache and metadata cache sizes.
        """
        import os
        
        stats = []
        stats.append("=== ServiceNow MCP Cache Statistics ===")
        stats.append("")
        
        # Query cache stats
        query_db_path = Path.home() / ".servicenow-mcp" / "query_cache.db"
        if query_db_path.exists():
            size_mb = os.path.getsize(query_db_path) / (1024 * 1024)
            conn = sqlite3.connect(str(query_db_path))
            count = conn.execute("SELECT COUNT(*) FROM query_cache").fetchone()[0]
            by_table = conn.execute(
                "SELECT table_name, COUNT(*) FROM query_cache GROUP BY table_name ORDER BY COUNT(*) DESC LIMIT 10"
            ).fetchall()
            conn.close()
            
            stats.append(f"Query Cache (5-minute TTL):")
            stats.append(f"  - Total entries: {count}")
            stats.append(f"  - Database size: {size_mb:.2f} MB")
            stats.append(f"  - Top tables:")
            for table, cnt in by_table:
                stats.append(f"    • {table}: {cnt} cached queries")
        else:
            stats.append("Query Cache: Not initialized")
        
        stats.append("")
        
        # Metadata cache stats
        meta_db_path = Path.home() / ".servicenow-mcp" / "metadata_cache.db"
        if meta_db_path.exists():
            size_mb = os.path.getsize(meta_db_path) / (1024 * 1024)
            conn = sqlite3.connect(str(meta_db_path))
            count = conn.execute("SELECT COUNT(*) FROM metadata_cache").fetchone()[0]
            by_type = conn.execute(
                "SELECT metadata_type, COUNT(*) FROM metadata_cache GROUP BY metadata_type"
            ).fetchall()
            conn.close()
            
            stats.append(f"Metadata Cache (30-90 day TTL):")
            stats.append(f"  - Total entries: {count}")
            stats.append(f"  - Database size: {size_mb:.2f} MB")
            stats.append(f"  - By type:")
            for mtype, cnt in by_type:
                stats.append(f"    • {mtype}: {cnt} entries")
        else:
            stats.append("Metadata Cache: Not initialized")
        
        stats.append("")
        
        # User preferences stats
        prefs_db_path = Path.home() / ".servicenow-mcp" / "user_preferences.db"
        if prefs_db_path.exists():
            size_mb = os.path.getsize(prefs_db_path) / (1024 * 1024)
            conn = sqlite3.connect(str(prefs_db_path))
            table_count = conn.execute("SELECT COUNT(*) FROM table_name_mappings").fetchone()[0]
            fields_count = conn.execute("SELECT COUNT(*) FROM essential_fields").fetchone()[0]
            conn.close()
            
            stats.append(f"User Preferences (persistent):")
            stats.append(f"  - Table name mappings: {table_count}")
            stats.append(f"  - Essential fields customizations: {fields_count}")
            stats.append(f"  - Database size: {size_mb:.2f} MB")
        else:
            stats.append("User Preferences: Not initialized")
        
        stats.append("")
        stats.append("Cache locations:")
        stats.append(f"  - {query_db_path}")
        stats.append(f"  - {meta_db_path}")
        stats.append(f"  - {prefs_db_path}")
        
        return "\n".join(stats)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    """Run the MCP server."""
    if not MCP_AVAILABLE:
        print("Error: MCP is not installed. Please install the required packages:", file=sys.stderr)
        print("  pip3 install -r requirements.txt", file=sys.stderr)
        sys.exit(1)

    stored = token_manager.list_authenticated()
    print(f"Starting ServiceNow OAuth MCP Server (with token optimization)...", file=sys.stderr)
    print(f"Active instance: {_active_instance} -> {INSTANCE_REGISTRY[_active_instance]}", file=sys.stderr)
    print(f"OAuth Client ID: {SERVICENOW_CLIENT_ID[:8]}...", file=sys.stderr)
    print(f"Callback URL: http://localhost:{SERVICENOW_REDIRECT_PORT}/callback", file=sys.stderr)
    if stored:
        print(f"Stored tokens found for: {', '.join(stored)}", file=sys.stderr)
    else:
        print(f"No stored tokens. Use the 'auth' tool to authenticate.", file=sys.stderr)
    print(f"Total instances available: {len(INSTANCE_REGISTRY)}", file=sys.stderr)
    print(f"Cache enabled: Query (5min TTL), Metadata (30-90 day TTL)", file=sys.stderr)

    mcp.run(transport='stdio')


if __name__ == "__main__":
    main()
