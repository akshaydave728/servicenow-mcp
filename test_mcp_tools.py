#!/usr/bin/env python3
"""Test script to verify ServiceNow MCP tools are working"""

import asyncio
import sys
import os
from dotenv import load_dotenv

# Load environment
load_dotenv()

# Import after path is set
sys.path.insert(0, os.path.dirname(__file__))

print("=" * 80)
print("Testing ServiceNow MCP Server Tools (OAuth Auth Code Flow)")
print("=" * 80)


async def test_tools():
    """Test all the MCP tools"""

    from mcpnow_servicenow import (
        nowtest,
        nowtestauth,
        auth_status,
        list_instances,
        get_partner_portal_memory,
        query_servicenow_table,
        token_manager,
    )

    print("\n1. Testing nowtest()...")
    try:
        result = await nowtest()
        print(f"   Result: {result}")
    except Exception as e:
        print(f"   Error: {e}")

    print("\n2. Testing list_instances()...")
    try:
        result = await list_instances()
        # Just show first few lines
        lines = result.split("\n")
        for line in lines[:10]:
            print(f"   {line}")
        if len(lines) > 10:
            print(f"   ... ({len(lines) - 10} more lines)")
    except Exception as e:
        print(f"   Error: {e}")

    print("\n3. Testing auth_status()...")
    try:
        result = await auth_status()
        print(f"   Result: {result}")
    except Exception as e:
        print(f"   Error: {e}")

    print("\n4. Testing nowtestauth() (requires prior auth)...")
    try:
        result = await nowtestauth()
        print(f"   Result: {result}")
    except Exception as e:
        print(f"   Error: {e}")

    print("\n5. Testing get_partner_portal_memory() (no auth needed)...")
    try:
        result = await get_partner_portal_memory()
        print(f"   Result: {result[:300]}...")
    except Exception as e:
        print(f"   Error: {e}")

    print("\n6. Checking stored tokens...")
    stored = token_manager.list_authenticated()
    if stored:
        print(f"   Stored tokens for: {', '.join(stored)}")
    else:
        print("   No stored tokens. Run 'auth' tool first to authenticate via browser.")

    print("\n" + "=" * 80)
    print("Test completed!")
    print("=" * 80)
    print("\nTo authenticate, use the 'auth' MCP tool in Claude. It will open your browser.")


if __name__ == "__main__":
    asyncio.run(test_tools())
