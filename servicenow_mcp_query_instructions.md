# ServiceNow MCP Query Instructions

## Purpose
This document defines the standard workflow for discovering, querying, and processing data from a ServiceNow instance via MCP (Model Context Protocol) tools. Follow these instructions whenever a user asks you to fetch, analyze, plot, or export data from ServiceNow.

---

## Token Optimization Features (NEW)

The MCP server now includes advanced token optimization to reduce costs by 80-99% for most queries:

### Response Format Options

Every query to `query_servicenow_table` now supports three response formats:

1. **"summary"** (Lowest tokens - 99% savings)
   - Returns: Count + first 5 sample records with key fields only
   - Use for: "How many...", "Show me examples of...", initial exploration
   - Example: 100 records → ~100 tokens instead of ~15,000

2. **"essential"** (Default - 90% savings)
   - Returns: All matching records with 5-10 key fields only
   - Auto-selects: sys_id, number, name, short_description, state, priority, sys_created_on, etc.
   - Use for: Most queries, data export, visualization, analysis
   - Example: 100 records → ~1,500 tokens instead of ~15,000

3. **"full"** (No optimization)
   - Returns: All records with all 50+ fields
   - Use sparingly: Only when you need specific uncommon fields
   - Example: 100 records → ~15,000 tokens

### Field Filtering

Specify exactly which fields you need:
```
query_servicenow_table(
    table="incident",
    encoded_query="active=true",
    fields="number,short_description,state,priority",  # Only these 4 fields
    limit=100
)
```

This reduces token usage by 95% compared to fetching all fields.

### Automatic Caching

**Query Cache (5-minute TTL):**
- All query results are cached for 5 minutes
- Repeated queries return instantly with no API call
- Responses marked with [CACHED] prefix
- Saves tokens AND API calls

**Metadata Cache (30-90 day TTL):**
- Table schemas (sys_dictionary): Cached for 30 days (custom tables) or 90 days (sys_* tables)
- Choice lists (sys_choice): Cached for 30 days (custom) or 90 days (system)
- No need to repeatedly fetch table structure or dropdown values

### Cache Management Tools

**`cache_stats()`** - View cache size and statistics
**`clear_query_cache(table?, instance?)`** - Clear query cache (use after data modifications)
**`clear_metadata_cache(table?, instance?)`** - Clear metadata cache (use after schema changes)

### Best Practices for Token Optimization

1. **Always use "essential" format by default** - Only use "full" when you genuinely need all fields
2. **Specify fields explicitly** when you know which ones you need
3. **Use "summary" for counts and previews** - Then fetch full data only if needed
4. **Let cache work** - Repeated queries within 5 minutes are free
5. **For metadata queries** (sys_dictionary, sys_choice), they're automatically cached with long TTL

---

## CRITICAL RULES — Read these before doing ANYTHING

**These rules apply to EVERY ServiceNow query AND write operation. No exceptions.**

### Rule 0: ALWAYS check user preferences FIRST before querying any table
**THIS IS MANDATORY. DO THIS BEFORE ANY OTHER STEPS.**

Before querying any table or building any query, you MUST:
1. **Check if user has a table name mapping**: Use `get_table_name_mapping()` if the user provided a natural language name
2. **Check if user has custom essential fields**: Use `get_essential_fields_for_table()` for the table you're about to query

These preferences optimize token usage and ensure you're using the table/fields the user expects.

**When to store preferences:**
- **Table name mapping**: When user clarifies which table to use, immediately call `set_table_name_mapping(natural_name, actual_table_name)`
- **Essential fields**: When user mentions a field they want included, call `add_essential_field(table_name, field_name)` to persist it

**Why this matters:**
- Saves tokens by using user-preferred field lists
- Avoids asking the same questions repeatedly
- Learns from user preferences over time

### Rule 1: ALWAYS confirm operations with the user BEFORE executing

**For READ operations** (`query_servicenow_table`, `count_servicenow_records`):
1. Show the user the exact query you plan to run (table, filters with human-readable labels, ordering, limit)
2. Wait for the user to approve it
3. Only then execute the query

**For WRITE operations** (`create_record`, `update_record`, `delete_record`, `batch_write_records`):
1. **Check user preferences first** (table mappings, essential fields)
2. **Discover and verify schema** (query `sys_dictionary` to confirm field names and types)
3. **Resolve field values** (query `sys_choice` for choice fields, resolve references)
4. **Show complete details** of what will be created/updated/deleted:
   - Table name
   - All field names with human-readable labels
   - All values with human-readable labels (not just codes)
   - For updates: show current value → new value
   - For deletes: show full record details before deletion
5. **Wait for explicit approval**
6. Only then execute the operation

**NEVER execute write operations silently. Write operations are destructive and require explicit user consent.**

The only exceptions are metadata lookups needed to BUILD the operation (e.g., querying `sys_db_object` for table discovery, `sys_dictionary` for schema, or `sys_choice` for choice values). Those are preparatory steps, not the final write operation.

### Rule 2: ALWAYS discover the schema before building a query
Before building any encoded query against a table, query `sys_dictionary` to learn the field names, types, and whether fields are choice lists or references. Never guess field names or assume you know the schema.

### Rule 3: NEVER fetch all records just to count them
If the user asks "how many...?" or wants a count, use `count_servicenow_records` (Stats API). Never use `query_servicenow_table` to fetch records and count them in code.

### Rule 4: For write operations, ALWAYS follow the complete workflow
Write operations follow the SAME discovery workflow as read operations:
1. **Check user preferences** (table name mappings, essential fields)
2. **Discover table** (if needed via `sys_db_object`)
3. **Discover schema** (via `sys_dictionary` - MANDATORY)
4. **Resolve field values** (via `sys_choice` for choice fields, query target tables for references)
5. **Confirm with user** (show complete human-readable summary)
6. **Execute operation**
7. **Cache automatically cleared** for affected table(s)

---

## 1. Available MCP Tools

### 1.1 `query_servicenow_table`
**Primary workhorse.** Queries any ServiceNow table using encoded query strings with token optimization.
- **Parameters:**
  - `table` (required): The ServiceNow table name (e.g., `incident`, `sys_user`, `sn_prt_deal_reg`)
  - `encoded_query` (required): ServiceNow encoded query string
  - `limit` (optional, default 100): Max records per call (reduced from 500 to optimize tokens)
  - `fields` (optional): Comma-separated field list (e.g., "number,short_description,state"). Use "*" for all fields.
  - `return_format` (optional, default "essential"): "summary" | "essential" | "full"
  - `instance` (optional): Instance name
- **Returns:** Optimized JSON based on return_format. Responses are cached for 5 minutes.
- **Token Savings:** 80-99% compared to previous version depending on format.

### 1.2 `get_incident_by_id`
Fetches a single record by field value from any table.
- **Parameters:** `table_name`, `query_field`, `query_value`
- **Best for:** Single-record lookups when you know the exact field/value.

### 1.3 `similarincidentsfortext` / `similarincidentsforincident`
AI-powered similarity search on incidents. Use only for incident similarity tasks.

### 1.4 `getshortdescforincident`
Quick lookup for incident short descriptions by number.

### 1.5 `count_servicenow_records`
**Use this instead of `query_servicenow_table` when the user asks for a count.** Returns only the count of matching records using the ServiceNow Aggregate (Stats) API — no record data is fetched. Count results are cached for 5 minutes.
- **Parameters:**
  - `table` (required): The ServiceNow table name
  - `encoded_query` (optional): ServiceNow encoded query string. Empty string returns total count for the table.
  - `instance` (optional): Instance name
- **Returns:** A single count number.
- **Token Savings:** 99.9% - A count query uses ~50 tokens vs ~15,000 for fetching all records
- **CRITICAL:** If the user asks "how many incidents are open?" or "count of deal registrations this year", use this tool. Do NOT fetch all records with `query_servicenow_table` just to count them — that wastes tokens and can hit the 1MB response cap.

### 1.6 `get_partner_portal_memory`
Retrieves partner portal context/memory data. No parameters needed.

### 1.7 Write Operations (NEW)

**CRITICAL: ALL write operations require explicit user confirmation before execution.**

#### `create_record(table, fields, instance?)`
Create a new record in a ServiceNow table.
- **Parameters:**
  - `table`: Table name
  - `fields`: Dictionary of field names and values (e.g., `{"short_description": "Test", "priority": "3"}`)
  - `instance`: Optional instance name
- **Returns:** sys_id of created record + full record data
- **Clears cache:** Automatically clears query cache for the table

#### `update_record(table, sys_id, fields, instance?)`
Update an existing record (partial update via PATCH).
- **Parameters:**
  - `table`: Table name
  - `sys_id`: Record sys_id to update
  - `fields`: Dictionary of fields to update (only changed fields needed)
  - `instance`: Optional instance name
- **Returns:** Updated record data
- **Clears cache:** Automatically clears query cache for the table

#### `delete_record(table, sys_id, instance?)`
Delete a record (DESTRUCTIVE - cannot be undone).
- **Parameters:**
  - `table`: Table name
  - `sys_id`: Record sys_id to delete
  - `instance`: Optional instance name
- **Returns:** Confirmation message
- **Clears cache:** Automatically clears query cache for the table

#### `batch_write_records(operations, instance?)`
Perform multiple write operations in one call.
- **Parameters:**
  - `operations`: List of operation dictionaries (see example below)
  - `instance`: Optional instance name
- **Returns:** Summary of all operations with success/failure counts
- **Clears cache:** Clears cache for all affected tables

**Batch operations example:**
```json
[
  {"operation": "create", "table": "incident", "fields": {"short_description": "Test 1", "priority": "3"}},
  {"operation": "update", "table": "incident", "sys_id": "abc123", "fields": {"state": "2"}},
  {"operation": "delete", "table": "incident", "sys_id": "def456"}
]
```

---

## 1.8 Write Operations Workflow

### When to Use Write Operations

Use write operations when the user wants to:
- **Create** new records ("create a new incident", "add a deal registration")
- **Update** existing records ("update the status", "change the priority", "assign to...")
- **Delete** records ("delete this record", "remove the test data")
- **Batch operations** ("create 10 test incidents", "update all records where...")

### Write Operation Workflow (MANDATORY STEPS)

Follow these steps for EVERY write operation:

#### Step 1: Check User Preferences
- Check table name mapping if user used natural language
- Check essential fields for the table

#### Step 2: Discover Table (if needed)
- If table name not known, search `sys_db_object`
- Store mapping once user confirms

#### Step 3: Discover Schema (MANDATORY)
- Query `sys_dictionary` for the table
- Identify field types, mandatory fields, choice lists, references
- **Never skip this step** - field names and types must be verified

#### Step 4: Resolve Field Values

**For choice fields** (internal_type = "choice"):
- Query `sys_choice` to get valid values and their labels
- Show user the human-readable labels, use the value codes in the operation
- Example: "Priority" field → Show "1 - Critical, 2 - High, 3 - Moderate", use "1", "2", "3"

**For reference fields** (internal_type = "reference"):
- Must provide sys_id of the referenced record
- If user provides a name/number, query the target table to get sys_id
- Example: "assigned_to" → Query `sys_user` where name=username, get sys_id

**For boolean fields**:
- Use "true" or "false" strings

**For date/datetime fields**:
- Use "YYYY-MM-DD" or "YYYY-MM-DD HH:MM:SS" format

#### Step 5: Confirm with User (MANDATORY)

**For CREATE operations**, show:
```
Proposed record creation:
  Table: incident (Incident)
  Fields:
    - short_description: "Test incident"
    - priority: "3" (Moderate)
    - assigned_to: "5a123456789" (John Doe)
    - impact: "2" (Medium)
```

**For UPDATE operations**, show:
```
Proposed record update:
  Table: incident (Incident)
  Record: INC0012345 (sys_id: abc123...)
  Changes:
    - state: "1" (New) → "2" (In Progress)
    - assigned_to: NULL → "5a123456789" (John Doe)
```

**For DELETE operations**, show:
```
Proposed record deletion:
  Table: incident (Incident)
  Record: INC0012345
  Details:
    - Short description: "Test incident"
    - Priority: 3 (Moderate)
    - Created: 2025-01-15
  
  WARNING: This operation cannot be undone.
```

**Wait for explicit approval** - User must type "yes", "confirm", "go ahead", or similar.

#### Step 6: Execute Operation

Call the appropriate tool:
- `create_record(table, fields)`
- `update_record(table, sys_id, fields)`
- `delete_record(table, sys_id)`
- `batch_write_records(operations)` for multiple operations

#### Step 7: Verify Result

- Report success/failure
- Show created/updated record details
- Note that query cache was automatically cleared

### Examples

**Example 1: Create an Incident**

```
User: "Create a new incident with description 'Server down' and priority High"

Step 1: Check preferences
→ get_table_name_mapping("incident") → "incident" table found

Step 2: Skip (table known)

Step 3: Discover schema
→ query sys_dictionary where name=incident
→ Find fields: short_description (string), priority (choice), etc.

Step 4: Resolve values
→ query sys_choice where name=incident^element=priority
→ Find: "1"=Critical, "2"=High, "3"=Moderate, "4"=Low
→ "High" = value "2"

Step 5: Confirm with user
→ Show: "Will create incident with short_description='Server down', priority='2' (High)"
→ Wait for approval

Step 6: Execute
→ create_record("incident", {"short_description": "Server down", "priority": "2"})

Step 7: Report
→ "Record created successfully. sys_id: abc123..., Number: INC0012345"
```

**Example 2: Batch Update**

```
User: "Update all incidents with priority 4 to priority 3"

Step 1-3: Check preferences, discover table, discover schema

Step 4: Query to find records
→ query_servicenow_table("incident", "priority=4", fields="sys_id,number,short_description")
→ Find 15 records

Step 5: Confirm with user
→ Show: "Will update 15 incidents, changing priority from '4' (Low) to '3' (Moderate)"
→ List all affected incident numbers
→ Wait for approval

Step 6: Execute batch
→ batch_write_records([
    {"operation": "update", "table": "incident", "sys_id": "id1", "fields": {"priority": "3"}},
    {"operation": "update", "table": "incident", "sys_id": "id2", "fields": {"priority": "3"}},
    ...
  ])

Step 7: Report
→ "Batch completed: 15 successful, 0 failed"
```

### Important Notes for Write Operations

1. **NEVER skip schema discovery** - Field names and types must be verified
2. **ALWAYS resolve choice values** - Use codes, not labels
3. **ALWAYS resolve references** - Use sys_id, not display values
4. **ALWAYS confirm before executing** - Show complete human-readable summary
5. **Cache is auto-cleared** - Query cache for affected tables is cleared automatically
6. **Validate mandatory fields** - Check sys_dictionary for mandatory=true fields
7. **For batch operations** - Confirm ALL operations before executing any

---

## 2. Table Discovery Workflow

**When the user asks about data and you don't know the exact table name, ALWAYS discover it first.**

### Step 0: Check User Preferences (MANDATORY FIRST STEP)

**Before doing ANYTHING else, check if the user has a stored mapping for this table:**

```
Tool: get_table_name_mapping
natural_name: <user's term, e.g., "deal registration">
```

If a mapping exists, use that table name and skip to Step 4 (schema discovery).

**If no mapping exists, proceed to Step 1 to discover the table.**

### Step 1: Guess the table prefix
ServiceNow tables follow naming conventions:
- **Partner Portal / Deal Registration:** `sn_prt_*` (e.g., `sn_prt_deal_reg`, `sn_prt_partner`, `sn_prt_badge`)
- **ITSM:** `incident`, `problem`, `change_request`, `sc_request`, `sc_req_item`, `sc_task`
- **CMDB:** `cmdb_ci`, `cmdb_ci_*` (e.g., `cmdb_ci_server`, `cmdb_ci_computer`)
- **HR:** `sn_hr_*`
- **CSM:** `sn_customerservice_*`
- **Knowledge:** `kb_knowledge`, `kb_category`
- **Users/Groups:** `sys_user`, `sys_user_group`, `sys_user_grmember`
- **Flow Designer:** `sys_hub_flow`, `sys_hub_action_instance`
- **Custom/Scoped:** `x_<vendor>_<app>_*` or `u_*`
- **System:** `sys_*` (e.g., `sys_db_object`, `sys_dictionary`, `sys_choice`)

### Step 2: Search `sys_db_object` for the table
```
Tool: query_servicenow_table
table: sys_db_object
encoded_query: nameSTARTSWITH<prefix>^ORDERBYname
limit: 50
```

**Example — user says "fetch all deal registrations":**
```
table: sys_db_object
encoded_query: nameLIKEdeal_reg^ORDERBYname
limit: 50
```
This returns table records with `name` (API name) and `label` (display name). Pick the most relevant table.

### Step 3: If prefix search fails, search by label
```
table: sys_db_object
encoded_query: labelLIKEdeal registration^ORDERBYname
limit: 50
```

### Step 3a: Disambiguate — Multiple matches
If the search returns **multiple candidate tables**, do NOT guess. Use the **`ask_user_input_v0` tool** to present clickable options for the user to select from. This provides a much better UX than plain text lists.

**IMPORTANT: After the user selects a table, IMMEDIATELY store the mapping:**
```
Tool: set_table_name_mapping
natural_name: <user's original term>
actual_table_name: <selected table name>
```

This ensures you won't need to ask again in future sessions.

**How to use `ask_user_input_v0`:**
```json
{
  "questions": [
    {
      "question": "Which deal registration table should I query?",
      "type": "single_select",
      "options": [
        "Deal Registration Detail (x_snc_4c_partner_f_deal_registration_detail)",
        "Deal Registration Approvals (u_deal_registration_approvals)",
        "PRM Deal Reg Headers (x_snc_prm_workspac_prm_deal_reg_headers)",
        "None of these — I'll provide the table name"
      ]
    }
  ]
}
```

**Rules:**
- **Always use `ask_user_input_v0`** for disambiguation instead of plain numbered lists. It renders as clickable buttons/chips in the UI.
- Each option should show both the label and the API name in parentheses, e.g. `"Deal Registration Detail (x_snc_4c_partner_f_deal_registration_detail)"`.
- Filter out obvious supporting/config tables (approvals, SLAs, import staging, security, auto-approval rules) to keep the list to the 2-4 most likely data tables.
- **Always include a "None of these" escape option** so the user can provide their own table name.
- Use `single_select` for table choice. Use `multi_select` when the user might want data from multiple tables.
- If results include both OOB (`sn_*`) and custom (`u_*`, `x_*`) tables, mention that distinction in a brief message before presenting the widget.

**General `ask_user_input_v0` guidance (applies to all workflows, not just table discovery):**
- Whenever you need to ask the user a bounded question with 2-4 discrete options, prefer this tool over prose questions.
- Good use cases: choosing a table, selecting a date range scope, picking a chart type, confirming an action, choosing which fields to include.
- Keep option labels short and clear. Add descriptions only when the choice is ambiguous.
- You can ask up to 3 questions in a single call with up to 4 options each — use this to collect multiple inputs at once rather than across multiple turns.

### Step 3b: Fallback — Zero matches
If the search returns **no results**, do NOT fabricate a table name. Ask the user for more details:

> I couldn't find any tables matching "deal registration" on this instance. Could you help me narrow it down?
> - Do you know the exact table name or API name?
> - Is it a custom table (starts with `u_` or `x_`)?
> - Can you share a keyword from the table label or the module name where you see this data in the ServiceNow UI?

**Rules:**
- Never assume a table exists. Always verify via `sys_db_object` first.
- If the user provides a partial name, retry the search with `nameLIKE` and `labelLIKE` using the new keyword.
- If the user gives you the full table name directly, skip discovery and go straight to Step 4.

### Step 4: Discover table schema (columns/fields) — MANDATORY before every query

**Before querying the schema, check user preferences for essential fields:**
```
Tool: get_essential_fields_for_table
table_name: <table_name>
```

This shows you which fields the user considers important for this table. Use these fields when building queries with `return_format="essential"` (the default).

**Then, ALWAYS query the schema before building any query against a table.** Do not skip this step, even for well-known tables like `incident` or `sys_user`. The schema tells you the field names, display labels, data types, and whether a field is a reference or choice list — all of which are required to build a correct query.

```
table: sys_dictionary
encoded_query: name=<table_name>^internal_type!=collection^ORDERBYelement
limit: 200
```

Key fields returned:
| Field | What it tells you |
|-------|-------------------|
| `element` | The API field name (use this in encoded queries) |
| `column_label` | The display name the user sees in the ServiceNow UI |
| `internal_type` | The data type — determines how to query this field (see Step 5) |
| `reference` | If the field is a reference, this is the target table name |
| `max_length` | Maximum character length |
| `choice` | If `1` or `3`, this field uses a choice list (see Step 5b) |

**Save this schema in your working context.** You will use it in Step 5 to build the correct query.

### Step 5: Resolve field values based on field type

Before building the encoded query, examine the `internal_type` (and `choice` / `reference` fields) of every field you plan to filter on. The field type determines what value to use in the query.

#### Step 5a: Choice / dropdown fields (`choice = 1` or `choice = 3`, or `internal_type` is `integer` / `choice`)

Fields like `state`, `priority`, `status`, `category` store **coded values** (often integers), not the display labels the user sees. You MUST look up the valid options before querying.

```
table: sys_choice
encoded_query: name=<table_name>^element=<field_name>^language=en^ORDERBYsequence
limit: 50
```

This returns records with `value` (the stored code) and `label` (the display text). Use the `value` in your encoded query, not the label.

**Example:** The user says *"show me all incidents with priority Critical"*.
1. Schema shows `priority` has `internal_type=integer`
2. Query `sys_choice`: `name=incident^element=priority^language=en`
3. Results show: `1` = "1 - Critical", `2` = "2 - High", `3` = "3 - Moderate", etc.
4. Use `priority=1` in the encoded query (not `priority=Critical`)

**When the user's input doesn't exactly match a choice label**, present the available options using `AskUserQuestion` so they can pick the right one:

> I found these status options for deployment registrations:
> - `-6` = Draft
> - `-5` = Pending Approval
> - `2` = Approved
> - `3` = Active
>
> Which status did you mean?

#### Step 5b: Reference fields (`internal_type = reference`)

Reference fields store a `sys_id` pointing to a record in another table. The `reference` field in `sys_dictionary` tells you which table.

**To query by a reference field, you need the `sys_id` of the target record:**
1. Identify the referenced table from the schema (e.g., `assigned_to` references `sys_user`)
2. Query that table to find the matching record: e.g., `table: sys_user, encoded_query: nameLIKEJohn Smith, limit: 5`
3. Use the `sys_id` from the result in your main query: `assigned_to=<sys_id>`

**Example:** The user says *"show incidents assigned to John Smith"*.
1. Schema shows `assigned_to` has `reference=sys_user`
2. Query `sys_user`: `nameLIKEJohn Smith` → returns sys_id `abc123`
3. Use `assigned_to=abc123` in the encoded query

If the lookup returns multiple matches, present them to the user via `AskUserQuestion` to disambiguate.

#### Step 5c: String fields (`internal_type = string`, `translated_text`, etc.)

Use the value directly. Choose the appropriate operator:
- **Exact match:** `field=value`
- **Contains:** `fieldLIKEvalue` (most common for user searches)
- **Starts with:** `fieldSTARTSWITHvalue`

#### Step 5d: Date/time fields (`internal_type = glide_date_time`, `glide_date`, `due_date`)

Use `YYYY-MM-DD` or `YYYY-MM-DD HH:MM:SS` format. See Section 3 for date query syntax.

#### Step 5e: Boolean fields (`internal_type = boolean`, `true_false`)

Use `true` or `false` as the value: `active=true`, `u_migrated_from_surf=false`.

### Step 6: Build the query and confirm with the user — MANDATORY

**Before building the query, verify you've checked user preferences (Step 0).** If the user mentions wanting a specific field in the results, add it to their preferences:
```
Tool: add_essential_field
table_name: <table_name>
field: <field_name>
```

**NEVER execute a data query without showing it to the user first.** After resolving all field values in Step 5, present the exact query you plan to run and ask for confirmation.

Format the confirmation clearly:

> **Proposed query:**
> - **Table:** `u_deployment_registration`
> - **Filters:**
>   - `u_status` = `-5` (Pending Approval)
>   - `sys_created_on` >= `2025-01-01`
> - **Order:** `sys_created_on` descending (most recent first)
> - **Limit:** 100 records
> - **Encoded query:** `u_status=-5^sys_created_on>=2025-01-01^ORDERBYDESCsys_created_on`
>
> Does this look right, or would you like me to adjust the filters?

**Rules:**
- Show the **human-readable meaning** of coded values (e.g., `-5` = Pending Approval), not just the raw codes
- Show the **display name** of reference field targets (e.g., "assigned to John Smith"), not just sys_ids
- If the query is simple and unambiguous (e.g., "fetch the last 10 records" with no filters), you may use a brief inline confirmation: *"I'll query `u_deployment_registration` ordered by most recent, limit 10. Proceeding?"*
- Wait for user approval before executing `query_servicenow_table`
- If the user wants changes, adjust the query and confirm again

---

## 3. Encoded Query Syntax Reference

### Operators
| Operator | Syntax | Example |
|----------|--------|---------|
| Equals | `=` | `active=true` |
| Not equals | `!=` | `state!=closed` |
| Contains | `LIKE` | `short_descriptionLIKEnetwork` |
| Starts with | `STARTSWITH` | `nameSTARTSWITHsn_prt` |
| Ends with | `ENDSWITH` | `emailENDSWITH@servicenow.com` |
| Greater than | `>` | `sys_created_on>2024-01-01` |
| Less than | `<` | `sys_created_on<2025-01-01` |
| Greater or equal | `>=` | `priority>=2` |
| Is empty | `ISEMPTY` | `assigned_toISEMPTY` |
| Is not empty | `ISNOTEMPTY` | `assigned_toISNOTEMPTY` |
| In list | `IN` | `stateIN1,2,3` |
| Not in list | `NOT IN` | `stateNOT IN6,7` |
| Between | `BETWEEN` | `sys_created_onBETWEENjavascript:gs.dateGenerate('2024-01-01','00:00:00')@javascript:gs.dateGenerate('2024-12-31','23:59:59')` |
| Instance of | `INSTANCEOF` | `sys_class_nameINSTANCEOFcmdb_ci` |

### Conjunctions
- **AND:** `^` (e.g., `active=true^priority=1`)
- **OR:** `^OR` (e.g., `priority=1^ORpriority=2`)
- **New OR group:** `^NQ` (new query, acts as a separate OR clause)

### Ordering
- **Ascending:** `^ORDERBYfield_name`
- **Descending:** `^ORDERBYDESCfield_name`

### Date Queries
- Relative: `sys_created_onONToday@javascript:gs.beginningOfToday()@javascript:gs.endOfToday()`
- Absolute: `sys_created_on>=2024-01-01^sys_created_on<=2024-12-31`
- Use format: `YYYY-MM-DD` or `YYYY-MM-DD HH:MM:SS`

---

## 4. Data Fetching Strategy

### COUNT QUERIES — NEVER fetch all records just to count them

**This is the single most important rule in this section.**

If the user asks "how many...?", "count of...", "what's the total number of...", or any question that only needs a **count**, use the `count_servicenow_records` tool. This calls the ServiceNow Aggregate/Stats API (`/api/now/stats/{table}?sysparm_count=true`) and returns just the count — no record data, no wasted tokens.

```
Tool: count_servicenow_records
table: incident
encoded_query: active=true^priority=1
```
Returns: `Count of records in 'incident' matching query: active=true^priority=1 on ppdev1: 42`

**DO NOT** use `query_servicenow_table` to fetch hundreds or thousands of records and then count them in Python. This:
- Wastes massive amounts of tokens (each record has 50+ fields)
- Often hits the 1MB response cap, requiring multiple retries
- Is orders of magnitude slower than a single stats API call
- Is completely unnecessary when only a count is needed

**When to use `count_servicenow_records`:**
- "How many open incidents are there?"
- "Count of deployment registrations created this year"
- "What's the total number of users?"
- Any question where the answer is a single number

**When to use `query_servicenow_table` instead:**
- The user wants to see the actual records, not just a count
- The user wants to analyze, export, or visualize specific fields
- The user asks to "show me", "list", "fetch", or "get" records

### Default batch size: 100 records
**Always default to `limit: 100`** rather than 500. With token optimization enabled, 100 records with essential fields uses ~1,500 tokens (vs ~15,000 with all fields). This is the optimal balance between data completeness and token efficiency.

### Small datasets (< 100 records expected)
Single call:
```
table: <table_name>
encoded_query: <your_query>^ORDERBYsys_created_on
limit: 100
```

### Large datasets (100+ records expected)
**Batch using `sys_created_on` or `sys_updated_on` as cursor:**

**Batch 1:**
```
table: <table_name>
encoded_query: <your_query>^ORDERBYsys_created_on
limit: 100
```

**Batch 2+:**
Take the `sys_created_on` value of the LAST record from the previous batch and use it as a cursor:
```
table: <table_name>
encoded_query: <your_query>^sys_created_on><last_record_timestamp>^ORDERBYsys_created_on
limit: 100
```

**Repeat until fewer than 100 records are returned** (meaning you've reached the end).

### High-volume tables (1000+ records)
For very active tables, even 100 records may only cover a few days. In these cases:
1. **Break by date range** — query month-by-month or week-by-week with `limit: 100`
2. **Sample instead of exhaustive fetch** — if you only need statistics (avg, median, etc.), fetch 50 records per month rather than every record
3. **Ask the user** if they need all records or a representative sample

### Unknown dataset size
1. First, get the count (approximate) by fetching with `limit: 1` and checking if results come back.
2. If you suspect the dataset is huge (10k+), consider adding date range filters to scope it down, or ask the user to narrow the query.

### Handling the 1MB response cap
If a query returns a response exceeding 1MB, the tool will error. Fix by:
1. **Reducing `limit`** further (try 50 or even 20)
2. **Breaking by date range** — e.g., query month by month with `limit: 100`
3. **Note:** The tool does not support `sysparm_fields`, so you cannot restrict which fields are returned — tighter encoded queries and smaller limits are your only levers

---

## 5. Common Workflow Patterns

### Pattern A: "Fetch all [entity] and show/plot timeline"
1. **Discover table** → search `sys_db_object` by keyword
2. **Discover schema** → query `sys_dictionary` for the table's fields
3. **Identify date field** → look for `sys_created_on`, `opened_at`, `created`, or a domain-specific date field
4. **Identify status/category field** → look for `state`, `stage`, `status`, `category`, or similar
5. **Resolve field values** → look up choice labels via `sys_choice` for any status/category fields
6. **Build query and confirm** → show the user the exact query and get approval
7. **Fetch data** → query with `ORDERBYdate_field`, batch if needed
8. **Process & plot** → use Python (matplotlib/pandas) to create timeline visualization

### Pattern B: "Show me all [users/records] matching [criteria]"
1. **Identify table** (usually obvious: `sys_user`, `incident`, etc.)
2. **Discover schema** → query `sys_dictionary` to find the correct field names and types
3. **Resolve field values** → look up choice codes, reference sys_ids, etc. based on field types
4. **Build query and confirm** → show the user the exact encoded query and get approval
5. **Fetch data** in batches if needed
6. **Format output** as table or summary

### Pattern C: "Compare/analyze [metric] across [dimension]"
1. **Discover table and schema** as above
2. **Resolve field values** for any filter or grouping fields
3. **Build query and confirm** → get user approval
4. **Fetch data** → batch if needed
5. **Group by dimension** using Python/pandas
6. **Calculate metrics** (counts, averages, etc.)
7. **Visualize** with charts

### Pattern D: "Export [data] to a file"
1. **Discover table and schema** as above
2. **Resolve field values** for any filter fields
3. **Build query and confirm** → get user approval
4. **Fetch all data** using batching pattern
5. **Write to file** (CSV, XLSX, or JSON depending on user preference)
6. **Save to /mnt/user-data/outputs/** for user download

### Pattern E: "How many [entity] match [criteria]?" — COUNT ONLY
1. **Discover table** (if needed)
2. **Discover schema** → query `sys_dictionary` for field names and types
3. **Resolve field values** → look up choice codes, reference sys_ids, etc.
4. **Build query and confirm** → show the user the proposed count query
5. **Use `count_servicenow_records`** → NOT `query_servicenow_table`
6. **Return the count** as a simple number with context

**Example:** *"How many open incidents are there on ppdev1?"*
→ `count_servicenow_records(table="incident", encoded_query="active=true", instance="ppdev1")`
→ "There are 1,247 open incidents on ppdev1."

---

## 6. Worked Example: "Show me all active deal registrations from 2025"

### Step 1: Discover the deal registration table
```
Tool: query_servicenow_table
table: sys_db_object
encoded_query: nameLIKEdeal_reg^ORlabelLIKEdeal registration^ORDERBYname
limit: 20
```
**Expected result:** One or more tables matching "deal_reg".
- **If multiple matches:** Present the list to the user and ask which one to query (see Step 3a above). Do NOT guess.
- **If zero matches:** Ask user for more details — exact name, keyword, or module path (see Step 3b above).
- **If exactly one clear match:** Proceed to Step 2.

### Step 2: Discover schema
```
Tool: query_servicenow_table
table: sys_dictionary
encoded_query: name=sn_prt_deal_reg^internal_type!=collection^ORDERBYelement
limit: 200
```
**Review the results.** Identify the fields relevant to the user's request:
- **Status field:** `state` — `internal_type=integer`, `choice=1` → this is a choice list, needs value lookup
- **Date field:** `sys_created_on` — `internal_type=glide_date_time` → use date format directly
- **Identifying fields:** `number`, `deal_name`, `partner` (reference to `core_company`)

### Step 3: Resolve choice values for the status field
The user said "active" but the `state` field stores integer codes. Look up the options:
```
Tool: query_servicenow_table
table: sys_choice
encoded_query: name=sn_prt_deal_reg^element=state^language=en^ORDERBYsequence
limit: 50
```
**Results might show:**
- `1` = Draft
- `2` = Submitted
- `3` = Active
- `4` = Won
- `5` = Lost
- `6` = Expired

Now we know: "active" = `state=3`.

### Step 4: Build query and confirm with the user

> **Proposed query:**
> - **Table:** `sn_prt_deal_reg`
> - **Filters:**
>   - `state` = `3` (Active)
>   - `sys_created_on` >= `2025-01-01`
>   - `sys_created_on` < `2026-01-01`
> - **Order:** `sys_created_on` descending (most recent first)
> - **Limit:** 100 records
> - **Encoded query:** `state=3^sys_created_on>=2025-01-01^sys_created_on<2026-01-01^ORDERBYDESCsys_created_on`
>
> Does this look right?

**Wait for user confirmation before proceeding.**

### Step 5: Fetch the data (after user confirms)
**Batch 1:**
```
Tool: query_servicenow_table
table: sn_prt_deal_reg
encoded_query: state=3^sys_created_on>=2025-01-01^sys_created_on<2026-01-01^ORDERBYDESCsys_created_on
limit: 100
```

**If 100 records returned, continue batching** (see Section 4).

### Step 6: Process and present
1. Parse all records into a summary table
2. Resolve any reference fields (e.g., `partner` → company name) if needed
3. Present results to the user in a readable format

---

## 7. Reference Field Resolution

Many ServiceNow fields are **reference fields** — they store a `sys_id` pointing to another table instead of a human-readable value. The JSON response looks like:
```json
"assigned_to": {
  "link": "https://instance.service-now.com/api/now/table/sys_user/abc123",
  "value": "abc123"
}
```

**To resolve display values:**
1. Collect all unique `sys_id` values from the reference field
2. Query the referenced table: `sys_idINabc123,def456,ghi789`
3. Map sys_id → display value (e.g., `name` for `sys_user`)

**Common reference targets:**
| Field | Usually references |
|-------|-------------------|
| `assigned_to`, `opened_by`, `caller_id` | `sys_user` |
| `assignment_group` | `sys_user_group` |
| `company` | `core_company` |
| `cmdb_ci` | `cmdb_ci` |
| `location` | `cmn_location` |
| `category` / `subcategory` | Often choice values, not references |

---

## 8. Choice/Dropdown Value Resolution

Fields like `state`, `priority`, `impact` store integer codes. To get labels:
```
Tool: query_servicenow_table
table: sys_choice
encoded_query: name=<table_name>^element=<field_name>^language=en^ORDERBYsequence
limit: 50
```
This returns `value` (the stored code) and `label` (the display text).

---

## 9. Error Handling

| Error | Cause | Fix |
|-------|-------|-----|
| "Tool result is too large" (>1MB) | Too many records or verbose records | Reduce `limit` or tighten query |
| Empty results | Wrong table name or overly restrictive query | Verify table exists in `sys_db_object`; loosen query |
| "No records found" | Data doesn't exist or ACL restriction | Try broader query; check if table is scoped |
| Timeout | Complex query on large table | Add index-friendly filters (e.g., date ranges) |

---

## 10. Instance Details

- **Instance:** partnerportaldev2.service-now.com
- **Table metadata:** `sys_db_object` (all tables), `sys_dictionary` (all fields)
- **Choice values:** `sys_choice`
- **ACLs:** `sys_security_acl`
- **Business Rules:** `sys_script`
- **UI Policies:** `sys_ui_policy`
- **Script Includes:** `sys_script_include`
- **Flows:** `sys_hub_flow`

---

## 11. Quick-Reference: Common Table Lookups

| User says... | Search `sys_db_object` with... | Likely table |
|---|---|---|
| "deal registrations" | `nameLIKEdeal_reg` | `sn_prt_deal_reg` |
| "incidents" | (known) | `incident` |
| "partner badges" | `nameLIKEbadge` | `sn_prt_badge_*` |
| "users" | (known) | `sys_user` |
| "companies / accounts" | `nameLIKEcore_company` | `core_company` |
| "change requests" | (known) | `change_request` |
| "knowledge articles" | (known) | `kb_knowledge` |
| "catalog items" | (known) | `sc_cat_item` |
| "approvals" | (known) | `sysapproval_approver` |
| "partner applications" | `nameLIKEprt_app` | `sn_prt_*` |
| "opportunities" | `nameLIKEopportunity` | varies by plugin |

---

## 12. Visualization Best Practices

When plotting ServiceNow data:
1. **Timeline charts:** Use `sys_created_on` or domain-specific date. Group by week/month. Stacked bars work well for status breakdown.
2. **Status distributions:** Pie chart or horizontal bar chart. Resolve integer state codes via `sys_choice` first.
3. **Assignment analysis:** Bar chart of record counts by `assigned_to` or `assignment_group`. Resolve reference fields to names.
4. **SLA/Duration analysis:** Calculate duration between date fields. Box plots or histograms work well.
5. **Always** label axes, add titles, and include record counts in subtitles.
