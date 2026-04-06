# ServiceNow MCP - Query Workflow for Claude

This document defines how to query ServiceNow instances via the MCP server with token optimization and user preference learning.

---

## CRITICAL: User Preferences - Check FIRST, Every Time

**Before ANY table query, you MUST check user preferences:**

### 1. Check Table Name Mapping
If the user uses a natural language name (e.g., "deal registration", "deployment reg"):
```
get_table_name_mapping(natural_name="deal registration")
```

**If mapping exists** → Use that table name  
**If no mapping exists** → Discover table via `sys_db_object`, then store the mapping when user clarifies

### 2. Check Essential Fields
Before querying any table:
```
get_essential_fields_for_table(table_name="u_opportunityregistration")
```

This returns the user's preferred fields for this table. The query tool will automatically use these.

### 3. Store Preferences When Learning

**When user clarifies which table:**
```
set_table_name_mapping(
    natural_name="deal registration",
    actual_table_name="u_opportunityregistration"
)
```

**When user wants a specific field included:**
```
add_essential_field(
    table_name="u_opportunityregistration",
    field="assigned_to"
)
```

**Why this matters:** User preferences persist forever. You learn from each interaction and avoid asking the same questions repeatedly. This also optimizes tokens by using only the fields users care about.

---

## Query Workflow

### Step 1: Check User Preferences (MANDATORY)
Always start by checking if user has preferences for this table/natural name.

### Step 2: Table Discovery (if needed)
If no mapping exists:
1. Search `sys_db_object` by name/label
2. If multiple matches, present options to user
3. Store the mapping once user selects

### Step 3: Check Essential Fields
Get the user's preferred essential fields for this table.

### Step 4: Discover Schema
Query `sys_dictionary` to get field types, references, and choices.

### Step 5: Resolve Field Values
- Choice fields → Query `sys_choice` for value codes
- Reference fields → Query target table for sys_id
- Use cached metadata (30-90 day TTL)

### Step 6: Confirm Query with User
Show the exact query you'll run (table, filters, ordering, limit) and wait for approval.

### Step 7: Execute Query
Use token-optimized parameters:
- Default: `return_format="essential"` (90% token savings)
- For counts: Use `count_servicenow_records` (99.9% savings)
- Specify `fields` if you need specific fields only

---

## Token Optimization

### Response Formats

- **"summary"**: Count + 5 sample records (~100 tokens for 100 records)
- **"essential"** (default): Key fields only (~1,500 tokens for 100 records)
- **"full"**: All fields (~15,000 tokens for 100 records)

Use "essential" by default. Only use "full" when you genuinely need uncommon fields.

### Automatic Caching

- **Query cache**: 5 minutes (responses marked [CACHED])
- **Metadata cache**: 30 days (custom tables) / 90 days (sys_* tables)
- **User preferences**: Permanent (until explicitly modified)

Let cache work for you - repeated queries are instant and free.

### Field Filtering

Always specify fields when you know which ones you need:
```
query_servicenow_table(
    table="incident",
    encoded_query="active=true",
    fields="number,short_description,state,priority",  # Only 4 fields
    return_format="essential"
)
```

---

## Important Rules

1. **Always check user preferences first** - Every single time
2. **Always confirm queries before executing** - Show the user what you'll run
3. **Never fetch records just to count** - Use `count_servicenow_records`
4. **Store preferences when learning** - Persist user clarifications
5. **Use cached metadata** - Don't repeatedly query schemas
6. **Default to "essential" format** - Only use "full" when needed

---

## Write Operations (NEW)

### Write Tools Available

- **`create_record(table, fields, instance?)`** - Create new record
- **`update_record(table, sys_id, fields, instance?)`** - Update existing record (partial update)
- **`delete_record(table, sys_id, instance?)`** - Delete record (destructive)
- **`batch_write_records(operations, instance?)`** - Multiple operations in one call

### Write Operations Workflow

**CRITICAL: Write operations follow the SAME workflow as read operations.**

1. **Check user preferences** (table mappings, essential fields)
2. **Discover table** (if needed via `sys_db_object`)
3. **Discover schema** (via `sys_dictionary` - MANDATORY)
4. **Resolve field values**:
   - Choice fields → Query `sys_choice` for valid codes
   - Reference fields → Query target table for sys_id
   - Show user human-readable labels, use codes in operation
5. **Confirm with user** (MANDATORY - show complete details):
   - Table name
   - All fields with labels
   - All values with labels (not just codes)
   - For updates: current value → new value
   - For deletes: full record details + warning
6. **Execute operation**
7. **Verify result** (cache auto-cleared)

### Write Operation Rules

1. **NEVER skip schema discovery** - Must verify field names and types
2. **ALWAYS resolve choice values** - Use value codes, not labels
3. **ALWAYS resolve references** - Use sys_id, not display values
4. **ALWAYS confirm before executing** - Show complete human-readable summary
5. **NEVER execute silently** - Write operations require explicit user approval
6. **Validate mandatory fields** - Check `sys_dictionary` for `mandatory=true`
7. **For batch operations** - Confirm ALL operations before executing any

### Write Examples

**Create an Incident:**
```
User: "Create incident with description 'Server down', priority High"

1. Check preferences → "incident" table
2. Discover schema → Get fields and types
3. Resolve values → Query sys_choice for priority → "2" = High
4. Confirm:
   "Will create incident:
   - short_description: 'Server down'
   - priority: '2' (High)"
5. User approves → Execute create_record()
6. Report: "Created INC0012345, sys_id: abc123..."
```

**Batch Update:**
```
User: "Update all low priority incidents to moderate"

1-3. Check preferences, discover table, schema
4. Query to find records → 15 incidents with priority=4
5. Confirm:
   "Will update 15 incidents:
   - INC0012345, INC0012346, ...
   - Change priority: '4' (Low) → '3' (Moderate)"
6. User approves → Execute batch_write_records()
7. Report: "15 successful, 0 failed"
```

---

## Available Tools Quick Reference

### User Preferences
- `get_table_name_mapping(natural_name)` - Look up table by natural name
- `set_table_name_mapping(natural_name, actual_table_name)` - Store mapping
- `list_table_name_mappings()` - View all mappings
- `get_essential_fields_for_table(table_name)` - Get preferred fields
- `set_essential_fields(table_name, fields)` - Set field list
- `add_essential_field(table_name, field)` - Add one field
- `list_essential_fields_mappings()` - View all field preferences

### Query Tools
- `query_servicenow_table(table, encoded_query, limit, fields, return_format)` - Main query tool
- `count_servicenow_records(table, encoded_query)` - Fast count (no data fetched)
- `get_incident_by_id(table_name, query_field, query_value)` - Single record lookup

### Cache Management
- `cache_stats()` - View cache and preferences statistics
- `clear_query_cache(table?, instance?)` - Clear query cache
- `clear_metadata_cache(table?, instance?)` - Clear metadata cache

### Authentication & Instances
- `auth(instance?)` - Authenticate via browser
- `list_instances()` - View all available instances
- `switch_instance(instance)` - Change active instance

---

## Example: First Time Querying "Deal Registrations"

```
User: "Show me all deal registrations from 2025"

Step 1: Check preferences
→ get_table_name_mapping("deal registration")
→ Result: No mapping found

Step 2: Discover table
→ query_servicenow_table(table="sys_db_object", encoded_query="nameLIKEdeal_reg")
→ Result: Multiple tables found

Step 3: Ask user to select
→ Present options, user selects "u_opportunityregistration"

Step 4: Store mapping
→ set_table_name_mapping("deal registration", "u_opportunityregistration")

Step 5: Check essential fields
→ get_essential_fields_for_table("u_opportunityregistration")
→ Result: Using defaults (no custom fields set)

Step 6: Build and confirm query
→ Show user: Query u_opportunityregistration where sys_created_on >= 2025-01-01

Step 7: Execute
→ query_servicenow_table(
    table="u_opportunityregistration",
    encoded_query="sys_created_on>=2025-01-01",
    return_format="essential"
  )
```

## Example: Subsequent Query (Preferences Stored)

```
User: "Show me deal registrations from last week"

Step 1: Check preferences
→ get_table_name_mapping("deal registration")
→ Result: "u_opportunityregistration" ✓

Step 2: Check essential fields
→ get_essential_fields_for_table("u_opportunityregistration")
→ Result: Returns stored preferred fields ✓

Step 3: Build and confirm query (skip table discovery entirely)
→ Confirm with user, then execute

RESULT: Instant query with optimized fields, no disambiguation needed
```

---

## Key Differences from Before

**OLD approach:**
- Ask user which table every time
- Fetch all 50+ fields every query
- No learning between sessions

**NEW approach:**
- Check preferences first
- Use user-preferred fields automatically
- Learn and remember user's choices
- 80-99% token savings

---

## When to View Preferences

```
# See all table name mappings
list_table_name_mappings()

# See all custom essential fields
list_essential_fields_mappings()

# View cache and preference statistics
cache_stats()
```

---

## Full Documentation

For complete details on encoded query syntax, field resolution, and advanced workflows, see `servicenow_mcp_query_instructions.md`.
