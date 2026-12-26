"""Place and cancel one order with the official MCP client, over the network.

python scripts/try_mcp.py http://localhost:8000
"""

import asyncio
import json
import sys

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def main(base_url: str) -> None:
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    async with httpx2.AsyncClient() as http:
        response = await http.post(f"{base_url}/api/eval/token", json=profile)
    token = response.raise_for_status().json()["token"]

    headers = {"Authorization": f"Bearer {token}"}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=60) as http,
        Client(streamable_http_client(f"{base_url}/mcp", http_client=http)) as client,
    ):

        async def call(tool: str, **arguments) -> dict:
            result = await client.call_tool(tool, arguments)
            if result.is_error:
                print(f"{tool}: refused -> {result.content[0].text}")
                return {}
            return result.structured_content

        print("tools:", ", ".join(t.name for t in (await client.list_tools()).tools))
        found = await call("search_restaurants", min_spice=3, max_price=300, max_eta_minutes=30)
        dish = found["results"][0]["dishes"][0]
        print("found:", json.dumps(dish))

        await call("place_order", confirmation_id="made-up")
        await call("add_to_cart", dish_id=dish["id"])
        preview = await call("preview_order")
        print("preview:", preview["total"], preview["confirmation_id"][:9] + "...")
        order = await call("place_order", confirmation_id=preview["confirmation_id"])
        print("order:", order["order_id"], order["status"])
        print("cancelled:", (await call("cancel_order", order_id=order["order_id"]))["status"])


if __name__ == "__main__":
    asyncio.run(main((sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")))
