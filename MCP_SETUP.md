# ServiceNow MCP Server - Setup Guide

This guide walks you through setting up the ServiceNow MCP server from scratch. The server connects Claude (Desktop or Code) to ServiceNow via OAuth 2.0 Authorization Code flow with browser-based SSO — no passwords stored anywhere.

## What's New: Token Optimization

This MCP server now includes advanced token optimization features that reduce Claude API costs by 80-99%:

- **Smart Response Formats**: Choose between summary/essential/full to control token usage
- **Field Filtering**: Request only the fields you need instead of all 50+ fields
- **Query Caching**: 5-minute cache for query results (no redundant API calls)
- **Metadata Caching**: 30-90 day cache for schemas and choice lists
- **Typical Savings**: 100 incident records = 1,500 tokens (vs 15,000 previously)

> **Tip:** If you have Claude Code available, paste this entire guide into a conversation and ask it to walk you through the setup. Claude can create files, install dependencies, and configure everything for you.

---

## Part 1: ServiceNow Instance Setup

These steps are performed by a ServiceNow admin on the target instance.

### 1.1 Create an OAuth Application Registry record

1. Log into your ServiceNow instance
2. Navigate to **System OAuth > Application Registry**
3. Click **New**, then select **Create an OAuth API endpoint for external clients**
4. Fill in the following fields:

| Field | Value |
|-------|-------|
| Name | `Claude MCP Server` (or any descriptive name) |
| Client ID | Auto-generated (copy this — you'll need it later) |
| Client Secret | Auto-generated (copy this — you'll need it later) |
| Redirect URL | `http://localhost:8789/callback` |
| Active | Checked |
| Refresh Token Lifespan | `8,640,000` (100 days — recommended) |
| Access Token Lifespan | `1800` (30 minutes — default) |

5. Click **Submit**

### 1.2 Verify the OAuth endpoint works

1. Navigate to `https://<your-instance>.service-now.com/oauth_auth.do?response_type=code&client_id=<YOUR_CLIENT_ID>&redirect_uri=http://localhost:8789/callback`
2. You should be redirected to your SSO login (e.g., OKTA)
3. If you see a login prompt or an "Allow" screen, the OAuth app is configured correctly
4. You can close the browser — you don't need to complete the flow yet

### 1.3 Replicate to other instances (if needed)

If you use multiple instances (dev, QA, staging), the OAuth Application Registry record needs to exist on each instance with the **same Client ID and Client Secret**. Clone the record or create it manually on each instance.

---

## Part 2: Local Machine Setup

### 2.1 Prerequisites

- **Python 3.10+** (3.12 recommended)
- **pip** (Python package manager)
- **Claude Code** or **Claude Desktop** installed

### 2.2 Create a project folder

Pick a location for the MCP server files. For example:

```bash
mkdir -p ~/ServiceNowMCP
cd ~/ServiceNowMCP
```

### 2.3 Create a Python virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 2.4 Install dependencies

Create a `requirements.txt` with:

```
mcp
httpx
python-dotenv
```

Then install:

```bash
pip install -r requirements.txt
```

### 2.5 Add the MCP server script

Copy `mcpnow_servicenow.py` into your project folder. This is the main MCP server file.

### 2.6 Create the `.env` file

Create a `.env` file in the same folder:

```bash
# OAuth 2.0 Application Credentials
SERVICENOW_CLIENT_ID=<your_client_id_from_step_1.1>
SERVICENOW_CLIENT_SECRET=<your_client_secret_from_step_1.1>

# Default active instance (the instance you'll query most often)
SERVICENOW_URL=https://<your-instance>.service-now.com

# Local callback server port for OAuth browser flow
SERVICENOW_REDIRECT_PORT=8789

# Request timeout in seconds
SERVICENOW_TIMEOUT=30.0
```

Replace the placeholder values with your actual credentials from Part 1.

---

## Part 3: Connect to Claude

You can use this MCP server with **Claude Code**, **Claude Desktop**, or both.

### 3.1 Claude Code

Create a `.mcp.json` file in your **workspace root** (the folder you open in your IDE):

```json
{
  "mcpServers": {
    "servicenow-oauth": {
      "command": "<absolute_path_to>/.venv/bin/python3",
      "args": ["<absolute_path_to>/mcpnow_servicenow.py"],
      "env": {
        "SERVICENOW_URL": "https://<your-instance>.service-now.com",
        "SERVICENOW_CLIENT_ID": "<your_client_id>",
        "SERVICENOW_CLIENT_SECRET": "<your_client_secret>",
        "SERVICENOW_REDIRECT_PORT": "8789"
      }
    }
  }
}
```

Replace all `<placeholder>` values. Use **absolute paths** for `command` and `args`.

### 3.2 Claude Desktop

Edit (or create) the file at:
- **macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows:** `%APPDATA%\Claude\claude_desktop_config.json`

Use the same JSON structure as 3.1 above.

After saving, **restart Claude Desktop** completely (quit and reopen).

---

## Part 4: Authenticate

The MCP server uses browser-based SSO. No passwords are stored — you log in through your browser just like you would log into ServiceNow normally.

### First-time authentication

1. In Claude, ask: *"Authenticate to ServiceNow"* (or use the `auth` tool directly)
2. Your browser will open to your ServiceNow instance's SSO login page
3. Log in via your identity provider (e.g., OKTA)
4. Click **Allow** when prompted
5. You'll see "Authentication Successful — you can close this window"
6. Back in Claude, you'll see a confirmation with token details

### Token persistence

- Tokens are saved to `~/.servicenow-mcp/tokens.json` (created automatically)
- Access tokens last 30 minutes and are **auto-refreshed** using the refresh token
- Refresh tokens last ~100 days
- You only need to re-authenticate when the refresh token expires

### Authenticating to other instances

```
Authenticate to surfdev1
```

or

```
Switch to ppdev1 and authenticate
```

The server supports all Partner Portal, SURF, and Events instances. Use `list_instances` to see them all.

---

## Part 5: Verify Everything Works

Ask Claude these in order:

1. **"Test the MCP server"** — should confirm the server is running
2. **"Show auth status"** — should show your token status
3. **"List all available instances"** — should show all instances with your active one marked
4. **"Test authentication"** — should confirm a successful authenticated API call
5. **"Query the incident table for the 5 most recent incidents"** — should return real data with optimized tokens
6. **"Show cache stats"** — should show cache is initialized and working

---

## Part 6: Add Query Instructions for Claude

The MCP server gives Claude the *tools* to talk to ServiceNow, but Claude also needs *instructions* on how to use them effectively — table discovery workflows, encoded query syntax, batching strategies, etc. These instructions live in a `CLAUDE.md` file that Claude Code automatically loads at the start of every session.

### 6.1 Create or update `CLAUDE.md`

In your **workspace root** (the same folder that contains `.mcp.json`), create a file called `CLAUDE.md`:

```bash
touch CLAUDE.md
```

### 6.2 Add the ServiceNow query instructions

Copy the entire contents of `servicenow_mcp_query_instructions.md` (included alongside the MCP server files) into `CLAUDE.md`:

```bash
cp "Test MCP/servicenow_mcp_query_instructions.md" CLAUDE.md
```

Or, if you already have a `CLAUDE.md` with other project instructions, **append** the ServiceNow instructions to it:

```bash
echo "" >> CLAUDE.md
cat "Test MCP/servicenow_mcp_query_instructions.md" >> CLAUDE.md
```

### 6.3 What this enables

Without `CLAUDE.md`, Claude can call the MCP tools but won't know:
- How to discover unknown tables via `sys_db_object`
- The encoded query syntax (`^`, `LIKE`, `STARTSWITH`, etc.)
- Batching strategies to avoid the 1MB response cap
- How to resolve reference fields and choice/dropdown values
- Best practices for visualization

With `CLAUDE.md` in place, Claude will automatically follow these workflows in every session — no need to explain them each time.

### 6.4 Important notes

- `CLAUDE.md` must be at the **workspace root** (the folder you open in your IDE), not inside a subfolder
- Claude Code loads `CLAUDE.md` automatically — no extra configuration needed
- If your workspace root differs from where the MCP server files live, that's fine — `CLAUDE.md` and `.mcp.json` both go at the workspace root, while the server script can be anywhere (referenced by absolute path in `.mcp.json`)
- Keep `CLAUDE.md` under ~200 lines if possible for best results, or split into multiple files referenced from the main one

---

## Part 7: Understanding Token Optimization

### How It Works

The MCP server automatically optimizes responses to minimize token usage:

1. **Field Filtering**: Only fetches essential fields by default (8-10 fields instead of 50+)
2. **Response Formats**:
   - `"summary"`: Count + 5 sample records (~100 tokens for 100 records)
   - `"essential"`: All records with key fields (~1,500 tokens for 100 records) — DEFAULT
   - `"full"`: All records with all fields (~15,000 tokens for 100 records)
3. **Caching**: Queries cached for 5min, metadata for 30-90 days

### Customizing Token Usage

You can explicitly control token usage in queries:

```
Query incident table with these parameters:
- encoded_query: active=true^priority=1
- fields: number,short_description,state  # Only 3 fields
- return_format: summary  # Just a preview
- limit: 50
```

This would return ~50 tokens instead of ~7,500 tokens.

### Cache Management

**View cache statistics:**
```
Show cache stats
```

**Clear caches when needed:**
```
Clear query cache for incident table
Clear metadata cache
```

**When to clear cache:**
- Query cache: After creating/updating/deleting records
- Metadata cache: After modifying table schemas or choice lists

---

## Troubleshooting

### "Not authenticated" error
Run the `auth` tool to authenticate via browser. Tokens may have expired.

### Browser doesn't open
Check that port 8789 is not in use by another process:
```bash
lsof -i :8789
```

### "OAuth state mismatch" error
Try authenticating again. This is a security check that fails if the browser session was interrupted.

### "Token refresh failed"
The refresh token has expired (typically after 100 days). Re-authenticate via the `auth` tool.

### Tools don't appear in Claude
- **Claude Code:** Verify `.mcp.json` is at the workspace root and contains valid JSON
- **Claude Desktop:** Verify `claude_desktop_config.json` path and contents, then fully restart the app
- Check that the Python path in `command` is correct (use the venv's Python, not the system Python)

### 401 errors on API calls
The server automatically retries once on 401 by refreshing the token. If it persists:
1. Run `logout` to clear tokens
2. Run `auth` to re-authenticate
3. Try the query again
