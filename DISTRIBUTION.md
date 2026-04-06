# ServiceNow MCP Server - Distribution Guide

## Overview

The ServiceNow MCP Server is a Model Context Protocol server that connects Claude (Desktop/Code) to ServiceNow instances with advanced token optimization features. This guide explains how to package and distribute the MCP server to other users.

## What's Included

This distribution includes token optimization features that reduce Claude API costs by 80-99%:

- **Smart Response Formats**: summary/essential/full to control token usage
- **Automatic Field Filtering**: Returns only essential fields by default
- **Query Caching**: 5-minute TTL for query results
- **Metadata Caching**: 30-90 day TTL for schemas and choice lists (sys_* tables = 90 days, custom tables = 30 days)
- **Cache Management Tools**: View stats and clear caches as needed

## Distribution Package Contents

To distribute this MCP server, package the following files:

```
servicenow-mcp/
├── mcpnow_servicenow.py          # Main MCP server script
├── requirements.txt               # Python dependencies
├── .env.example                   # Template for environment variables
├── MCP_SETUP.md                   # Complete setup guide
├── servicenow_mcp_query_instructions.md  # Query workflow instructions for Claude
├── DISTRIBUTION.md                # This file
└── README.md                      # Quick start guide
```

### File Descriptions

**mcpnow_servicenow.py**
- The main MCP server implementation
- Includes OAuth 2.0 authentication, query optimization, and caching
- ~1400 lines of Python code
- No modifications needed by end users

**requirements.txt**
```
mcp
httpx
python-dotenv
```

**.env.example**
```bash
# OAuth 2.0 Application Credentials (from ServiceNow)
SERVICENOW_CLIENT_ID=your_client_id_here
SERVICENOW_CLIENT_SECRET=your_client_secret_here

# Default active instance
SERVICENOW_URL=https://your-instance.service-now.com

# Local callback server port for OAuth browser flow
SERVICENOW_REDIRECT_PORT=8789

# Request timeout in seconds
SERVICENOW_TIMEOUT=30.0
```

**MCP_SETUP.md**
- Complete setup guide for end users
- Covers ServiceNow OAuth app creation, local setup, Claude configuration, and troubleshooting

**servicenow_mcp_query_instructions.md**
- Detailed instructions for Claude on how to use the MCP tools
- Table discovery workflows, encoded query syntax, token optimization best practices
- Should be copied to user's workspace as `CLAUDE.md`

## Packaging for Distribution

### Option 1: GitHub Repository (Recommended)

1. Create a new GitHub repository:
   ```bash
   git init servicenow-mcp
   cd servicenow-mcp
   ```

2. Add all distribution files:
   ```bash
   cp mcpnow_servicenow.py servicenow-mcp/
   cp requirements.txt servicenow-mcp/
   cp MCP_SETUP.md servicenow-mcp/
   cp servicenow_mcp_query_instructions.md servicenow-mcp/
   cp DISTRIBUTION.md servicenow-mcp/
   cp .env.example servicenow-mcp/
   ```

3. Create README.md (see below)

4. Commit and push:
   ```bash
   git add .
   git commit -m "Initial release with token optimization"
   git push origin main
   ```

5. Create a release tag:
   ```bash
   git tag -a v2.0.0 -m "Token optimization release"
   git push origin v2.0.0
   ```

### Option 2: ZIP Archive

1. Create distribution directory:
   ```bash
   mkdir servicenow-mcp-v2.0.0
   ```

2. Copy all files to the directory

3. Create archive:
   ```bash
   zip -r servicenow-mcp-v2.0.0.zip servicenow-mcp-v2.0.0/
   ```

4. Distribute via email, file share, or internal repository

### Option 3: Internal Package Repository

For organizations with internal Python package repositories:

1. Create `setup.py`:
   ```python
   from setuptools import setup, find_packages
   
   setup(
       name="servicenow-mcp",
       version="2.0.0",
       description="ServiceNow MCP Server with token optimization",
       py_modules=["mcpnow_servicenow"],
       install_requires=[
           "mcp",
           "httpx",
           "python-dotenv",
       ],
       python_requires=">=3.10",
   )
   ```

2. Build and upload:
   ```bash
   python setup.py sdist
   twine upload dist/* --repository-url https://your-internal-pypi.com
   ```

## User Installation Instructions

Provide these instructions to end users:

### Quick Start

1. **Clone or download** the repository:
   ```bash
   git clone https://github.com/your-org/servicenow-mcp.git
   cd servicenow-mcp
   ```

2. **Create Python virtual environment**:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\activate
   ```

3. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure OAuth credentials**:
   ```bash
   cp .env.example .env
   # Edit .env with your ServiceNow OAuth credentials
   ```

5. **Configure Claude** (see MCP_SETUP.md for details):
   
   Add to `.mcp.json` (Claude Code) or `claude_desktop_config.json` (Claude Desktop):
   ```json
   {
     "mcpServers": {
       "servicenow-oauth": {
         "command": "/absolute/path/to/.venv/bin/python3",
         "args": ["/absolute/path/to/mcpnow_servicenow.py"],
         "env": {
           "SERVICENOW_URL": "https://your-instance.service-now.com",
           "SERVICENOW_CLIENT_ID": "your_client_id",
           "SERVICENOW_CLIENT_SECRET": "your_client_secret"
         }
       }
     }
   }
   ```

6. **Copy query instructions**:
   ```bash
   cp servicenow_mcp_query_instructions.md /path/to/your/workspace/CLAUDE.md
   ```

7. **Restart Claude** and authenticate:
   ```
   Authenticate to ServiceNow
   ```

See `MCP_SETUP.md` for complete setup instructions.

## Prerequisites for End Users

**Required:**
- Python 3.10 or higher
- Claude Code or Claude Desktop
- ServiceNow instance with OAuth app configured
- OAuth Client ID and Client Secret

**Optional:**
- Git (for cloning repository)
- Basic familiarity with terminal/command line

## ServiceNow Admin Setup

Before distributing to users, ensure ServiceNow OAuth app is configured:

1. Navigate to **System OAuth > Application Registry**
2. Create new OAuth API endpoint:
   - Name: `Claude MCP Server`
   - Redirect URL: `http://localhost:8789/callback`
   - Refresh Token Lifespan: `8,640,000` seconds (100 days)
   - Access Token Lifespan: `1800` seconds (30 minutes)
3. Copy Client ID and Client Secret
4. Share credentials securely with users (encrypted email, password manager, etc.)

**Important**: The same OAuth app can be used by multiple users. Each user authenticates individually via browser SSO.

## Token Optimization Benefits

Communicate these benefits to users:

| Scenario | Before Optimization | After Optimization | Savings |
|----------|--------------------|--------------------|---------|
| 100 incident records (all fields) | ~15,000 tokens | ~1,500 tokens | 90% |
| 100 incident records (summary) | ~15,000 tokens | ~100 tokens | 99% |
| Count query (500 records) | ~75,000 tokens | ~50 tokens | 99.9% |
| Repeated query (cached) | ~15,000 tokens | ~1,500 tokens + no API call | 90% + faster |
| Schema lookup (cached) | ~500 tokens per query | ~500 tokens once/30-90 days | 99%+ over time |

**Estimated cost savings**: 80-99% reduction in Claude API costs for ServiceNow queries.

## Cache Storage

Inform users that cache files are stored locally:

- **Location**: `~/.servicenow-mcp/`
- **Files**:
  - `tokens.json` - OAuth tokens (encrypted, owner-only permissions)
  - `query_cache.db` - Query results (5-minute TTL)
  - `metadata_cache.db` - Schemas and choice lists (30-90 day TTL)
- **Size**: Typically < 10 MB
- **Privacy**: All data stored locally, never transmitted except to ServiceNow

Users can view cache stats with: `Show cache stats`

## Support and Troubleshooting

Point users to:

1. **MCP_SETUP.md** - Complete setup and troubleshooting guide
2. **servicenow_mcp_query_instructions.md** - Query syntax and best practices
3. Your internal support channel/documentation

Common issues and solutions:

- **"Not authenticated"** → Run `auth` tool
- **Tools don't appear** → Check `.mcp.json` paths are absolute, restart Claude
- **401 errors** → Clear tokens with `logout`, then re-authenticate
- **High token usage** → Ensure using "essential" format, check cache is enabled

## Version History

**v2.0.0** (Current)
- Token optimization with smart response formats
- Query caching (5-minute TTL)
- Metadata caching (30-90 day TTL)
- Field filtering support
- Cache management tools

**v1.0.0**
- Initial release
- OAuth 2.0 authentication
- Multi-instance support
- Basic query tools

## License and Usage

Specify your organization's license terms here. Suggested:

```
Internal use only - [Your Organization Name]
Not for external distribution without approval.
```

Or for open source:

```
MIT License - See LICENSE file for details
```

## Feedback and Contributions

If accepting feedback/contributions:

- **Issue tracker**: [GitHub Issues URL]
- **Internal wiki**: [Your internal documentation URL]
- **Contact**: [Support email or Slack channel]

## Updating to New Versions

To update users to a new version:

1. **Communicate changes** via email/Slack
2. **Provide migration notes** if breaking changes exist
3. **Update instructions**:
   ```bash
   cd servicenow-mcp
   git pull origin main  # Or download new ZIP
   pip install -r requirements.txt --upgrade
   # Restart Claude
   ```

4. **Clear caches if schema changes**:
   ```
   Clear metadata cache
   ```

## Security Considerations

**Important notes for users:**

1. **Never commit `.env` file** - Contains OAuth credentials
2. **OAuth tokens are sensitive** - Stored with 0600 permissions in `~/.servicenow-mcp/tokens.json`
3. **Use HTTPS only** - All ServiceNow connections use TLS
4. **Refresh tokens expire** - Re-authenticate every ~100 days
5. **Cache contains data** - Cache files may contain sensitive ServiceNow data; ensure proper disk encryption

## Performance Optimization Tips for Users

Share these tips:

1. **Use "essential" format** by default (90% token savings)
2. **Use "summary" for exploration** (99% token savings)
3. **Specify fields explicitly** when you know what you need
4. **Let cache work** - Repeated queries within 5 minutes are instant and free
5. **Use `count_servicenow_records`** for counts, never fetch all records just to count
6. **Clear cache after data changes** to ensure fresh results

---

## Questions?

For setup questions, refer users to `MCP_SETUP.md`.

For token optimization questions, refer users to the "Token Optimization Features" section in `servicenow_mcp_query_instructions.md`.
