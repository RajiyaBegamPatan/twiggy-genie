# Twiggy Genie

Order food from any AI assistant, over MCP. Built for India AI Open, Round 2 (AI Engineer, Build).

**Live:** https://twiggy-genie-gamma-orpin.vercel.app (MCP endpoint: `/mcp`, API docs: `/docs`)

- **Commerce API:** accounts, restaurants, search, carts, orders and an order-status simulator
- **MCP server** at `/mcp`: Streamable HTTP, one bearer token per user
- **Genie web app:** in progress

## Run it

Needs Python 3.12 or newer.

```bash
python -m venv .venv
.venv\Scripts\activate            # Mac or Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

With no settings it creates a local SQLite database and loads the dataset. To use Postgres, copy
`.env.example` to `.env`, set `DATABASE_URL`, and run `python -m app.seed` once.

API docs are at http://localhost:8000/docs. Run the tests with `pytest`.

## Get a test token

```bash
curl -X POST http://localhost:8000/api/eval/token -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

For the live app, use `https://twiggy-genie-gamma-orpin.vercel.app` instead of `http://localhost:8000`.

This creates a fresh user with that profile and returns `{"token": "..."}`. If you have an account, log in and
call `POST /api/me/mcp-token` instead.

## Connect an MCP client

MCP Inspector:

```bash
npx @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http \
  --header "Authorization: Bearer YOUR_TOKEN" --method tools/list
```

Or run `python scripts/try_mcp.py http://localhost:8000`, which places and cancels an order with the official
Python client.

## Tools

| Tool | What it does |
|---|---|
| `search_restaurants` | Safe dishes in the user's city, by text, cuisine, price, rating, spice or delivery time |
| `get_menu` | Full menu, with `allowed: false` on dishes this user can't have |
| `add_to_cart` | Adds a dish, or refuses it with a reason |
| `update_cart_item` | Sets a quantity, or 0 to remove (an extra tool, for "make it two") |
| `view_cart` | Items, total and delivery time |
| `preview_order` | Final total and a `confirmation_id` |
| `place_order` | Needs that `confirmation_id` |
| `track_order` | Status and timeline |
| `cancel_order` | Works until the restaurant starts cooking |

## Rules enforced in code

- A dish that contains the user's allergen or breaks their diet can't be added, previewed or ordered.
- A confirmation id belongs to one user and one exact cart, expires after 10 minutes and works once.
- Above ₹2,000, or above the user's own budget, the first `place_order` is refused and needs a second yes.
- Closed restaurants and restaurants in other cities can't take orders.
- Hidden instructions are removed from restaurant descriptions, and no tool can change the delivery address.

**Known limit:** with someone else's assistant, the server can force the second confirmation step, but it can't
see whether a person really typed "yes".

## Choices worth knowing

- **Delivery time** = prep time + straight-line distance at 25 km/h. There is no geocoding, so a user is placed
  at the centre of their city.
- **Open or closed** follows the dataset's `is_open` field. Opening hours are shown but not enforced.
- **Order status** is worked out from the time since the order was placed, 10x faster than real life.

## Hosting

Vercel runs the app and Neon runs Postgres, both in Singapore. All tests also pass on a temporary Neon branch:
set `TEST_DATABASE_URL` and run `pytest`.

## Feature status

| Requirement | Status |
|---|---|
| M1 Auth and profile | API done, web pages to do |
| M2 Commerce API | Done |
| M3 MCP server | Done, tested with MCP Inspector and the official Python client |
| M4 Genie agent | To do |
| M5 Guardrails in code | Done on the server |
| M6 Evals | To do |

## AI usage log

| Date | Tool | Used for |
|---|---|---|
| 26 Dec 2026 | Claude Code (Claude Opus 5.6) | Studied the dataset, proposed the design, wrote the backend, MCP server and tests, and deployed to Vercel and Neon |
