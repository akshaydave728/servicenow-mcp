# ServiceNow MCP Server

> **Token-Optimized MCP Server for Claude + ServiceNow Integration**

Connect Claude (Desktop/Code) to ServiceNow with OAuth 2.0 authentication and intelligent caching that reduces API costs by 80-99%.

## Quick Facts

- **Authentication**: OAuth 2.0 with browser-based SSO (no passwords stored)
- **Token Savings**: 80-99% reduction in Claude API costs
- **Caching**: Query results (5min TTL) + Metadata (30-90 day TTL)
- **Multi-Instance**: Switch between dev/qa/uat/prod instances
- **Smart Responses**: summary/essential/full formats to control token usage

## Installation

### Prerequisites
- Python 3.10+
- Claude Code or Claude Desktop
- ServiceNow OAuth app credentials (Client ID & Secret)

### Setup Steps

1. **Clone or download** this repository

2. **Create virtual environment**:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate  # Windows: .venv\Scripts\activate
   ```

3. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure OAuth**:
   ```bash
   cp .env.example .env
   # Edit .env with your ServiceNow credentials
   ```

5. **Configure Claude** - Add to `.mcp.json` (Claude Code) or `claude_desktop_config.json` (Claude Desktop):
   ```json
   {
     "mcpServers": {
       "servicenow-oauth": {
         "command": "/absolute/path/.venv/bin/python3",
         "args": ["/absolute/path/mcpnow_servicenow.py"],
         "env": {
           "SERVICENOW_URL": "https://your-instance.service-now.com",
           "SERVICENOW_CLIENT_ID": "your_client_id",
           "SERVICENOW_CLIENT_SECRET": "your_client_secret"
         }
       }
     }
   }
   ```

6. **Add query instructions**:
   ```bash
   cp servicenow_mcp_query_instructions.md /your/workspace/CLAUDE.md
   ```

7. **Restart Claude** and authenticate:
   ```
   Authenticate to ServiceNow
   ```

📖 **Full setup guide**: See `MCP_SETUP.md` for detailed instructions and troubleshooting.

## Token Optimization Features

### Response Formats

Control token usage with three response formats:

| Format | Token Usage | Use Case |
|--------|-------------|----------|
| **summary** | ~100 tokens (99% savings) | Counts, previews, exploration |
| **essential** | ~1,500 tokens (90% savings) | Most queries, analysis, export |
| **full** | ~15,000 tokens (no optimization) | When you need all fields |

*Example: 100 incident records*

### Automatic Caching

**Query Cache (5-minute TTL)**
- Repeated queries return instantly
- No redundant API calls
- Responses marked with `[CACHED]`

**Metadata Cache (30-90 day TTL)**
- Table schemas: 30 days (custom) / 90 days (sys_*)
- Choice lists: 30 days (custom) / 90 days (sys_*)
- Dramatically reduces overhead for schema lookups

### Field Filtering

Request only the fields you need:

```
Query incident table:
- fields: number,short_description,state,priority
- return_format: essential
- limit: 100
```

Result: ~800 tokens instead of ~15,000 tokens (95% savings)

## Available Tools

### Core Query Tools
- **`query_servicenow_table`** - Optimized table queries with caching
- **`count_servicenow_records`** - Fast counts via Stats API (no data fetched)
- **`get_incident_by_id`** - Single record lookup

### Authentication & Instances
- **`auth`** - Authenticate via browser SSO
- **`auth_status`** - Check authentication status
- **`list_instances`** - View all available instances
- **`switch_instance`** - Change active instance
- **`logout`** - Clear stored tokens

### Cache Management
- **`cache_stats`** - View cache size and statistics
- **`clear_query_cache`** - Clear query results cache
- **`clear_metadata_cache`** - Clear schema/choice cache

### Incident Tools
- **`getshortdescforincident`** - Get incident description
- **`similarincidentsfortext`** - Find similar incidents by text
- **`similarincidentsforincident`** - Find similar incidents by number

## Cost Comparison

| Scenario | Before | After | Savings |
|----------|--------|-------|---------|
| 100 incidents (all fields) | 15,000 tokens | 1,500 tokens | 90% |
| 100 incidents (summary) | 15,000 tokens | 100 tokens | 99% |
| Count 500 records | 75,000 tokens | 50 tokens | 99.9% |
| Schema lookup (repeated) | 500 tokens/query | 500 tokens once/month | 99%+ |

**Estimated savings: $50-200/month** for typical usage (varies by query volume)

## Usage Examples

### Basic Query with Optimization
```
Query the incident table:
- encoded_query: active=true^priority=1
- return_format: essential  # 90% token savings
- limit: 100
```

### Count Without Fetching Data
```
Count incidents where active=true^priority=1
```

### Custom Fields
```
Query incident table:
- encoded_query: active=true
- fields: number,short_description,state
- return_format: essential
- limit: 50
```

### View Cache Statistics
```
Show cache stats
```

### Clear Cache After Updates
```
Clear query cache for incident table
```

## Supported Instances

**Partner Portal**: ppdev1-4, ppsedev, ppqa1-4, ppseqa, ppuat1-4, ppseuat, ppstage  
**SURF**: surfdev1-3, surfsedev, surfqa1-3, surfseqa, surfuat1-3, surfseuat, surfstage  
**Events**: eventsdev1, eventsqa, eventsuat, eventsstage

## Cache Storage

Cache files are stored locally at:
- `~/.servicenow-mcp/tokens.json` - OAuth tokens (encrypted)
- `~/.servicenow-mcp/query_cache.db` - Query results (5min TTL)
- `~/.servicenow-mcp/metadata_cache.db` - Schemas/choices (30-90 day TTL)

Typical size: < 10 MB

## Troubleshooting

**Tools don't appear in Claude**
- Verify `.mcp.json` uses absolute paths
- Restart Claude completely

**"Not authenticated" error**
- Run: `Authenticate to ServiceNow`
- Tokens may have expired after 100 days

**High token usage despite optimization**
- Check you're using "essential" format (default)
- Run `cache stats` to verify cache is working
- Specify `fields` parameter for specific fields only

**401 errors**
- Run: `logout` then `auth` to re-authenticate

📖 **Full troubleshooting**: See `MCP_SETUP.md`

## Documentation

- **`MCP_SETUP.md`** - Complete setup guide with troubleshooting
- **`servicenow_mcp_query_instructions.md`** - Query workflows for Claude (copy to CLAUDE.md)
- **`DISTRIBUTION.md`** - Packaging and distribution guide for admins

## Version

**v2.0.0** - Token Optimization Release

**New in this version:**
- Smart response formats (summary/essential/full)
- Query caching with 5-minute TTL
- Metadata caching with 30-90 day TTL
- Automatic field filtering
- Cache management tools
- 80-99% token cost reduction

## Requirements

```
mcp
httpx
python-dotenv
```

Python 3.10 or higher required.

## Security

- OAuth tokens stored with 0600 permissions
- All connections use HTTPS/TLS
- No passwords stored (browser SSO only)
- Refresh tokens expire after ~100 days

## Support

For issues or questions:
1. Check `MCP_SETUP.md` troubleshooting section
2. Review `servicenow_mcp_query_instructions.md` for query best practices
3. Contact your ServiceNow admin for OAuth credentials

## License

[Your license terms here]

---

**Built for Claude Code & Claude Desktop** • **Optimized for cost and performance**
