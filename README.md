# Twiggy Genie

Order food from any AI assistant, over MCP. Built for India AI Open, Round 2 (AI Engineer, Build).

**Live:** https://twiggy-genie-gamma-orpin.vercel.app (MCP endpoint: `/mcp`, API docs: `/docs`)

- **Commerce API:** accounts, restaurants, search, carts, orders and an order-status simulator
- **MCP server** at `/mcp`: Streamable HTTP, one bearer token per user
- **Genie:** a chat website with a live cart, visible tool steps and live order tracking

[ARCHITECTURE.md](ARCHITECTURE.md) has the diagrams, data model and trade-offs.

## Try it in a minute

No test login is needed:

- **Website:** choose a diet and allergens on the first screen and press **Start ordering**. You get your own guest
  account and cart. Try "something spicy under ₹300", then "make it two", then "yes".
- **Sign up and log in:** press **Sign up** at the top. Guests can do it too, and keep their cart. The email isn't checked, so
  a made-up one works. We don't share one login, because everyone using it would share one cart.
- **API and MCP:** [get a test token](#get-a-test-token).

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

Genie needs an AI key: put `OPENAI_API_KEY`, `GEMINI_API_KEY` or `GROQ_API_KEY` in `.env`. The last two have free tiers. Everything
else, including the MCP server, works without them.

The site is at http://localhost:8000 and the API docs at http://localhost:8000/docs. Run the tests with `pytest`.

## Get a test token

```bash
curl -X POST http://localhost:8000/api/eval/token -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

For the live app, use `https://twiggy-genie-gamma-orpin.vercel.app` instead of `http://localhost:8000`.

This creates a fresh user with that profile and returns `{"token": "..."}`. If you have an account, log in and
call `POST /api/me/mcp-token` instead.

## Connect an MCP client

The address is `https://twiggy-genie-gamma-orpin.vercel.app/mcp`, or `http://localhost:8000/mcp` on your computer. Every
client needs the header `Authorization: Bearer YOUR_TOKEN`. On the website, **Connect your AI** makes a token for you.

**MCP Inspector** (tested):

```bash
npx @modelcontextprotocol/inspector --cli http://localhost:8000/mcp --transport http \
  --header "Authorization: Bearer YOUR_TOKEN" --method tools/list
```

**Official Python client** (tested): `python scripts/try_mcp.py http://localhost:8000` places and cancels an order.

**Claude Code** (from its documentation, not tested by us):

```bash
claude mcp add --transport http twiggy https://twiggy-genie-gamma-orpin.vercel.app/mcp --header "Authorization: Bearer YOUR_TOKEN"
```

**Cursor** (from its documentation, not tested by us), in `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "https://twiggy-genie-gamma-orpin.vercel.app/mcp",
      "headers": { "Authorization": "Bearer YOUR_TOKEN" }
    }
  }
}
```

Then ask your assistant: "Find me something spicy under ₹300 on Twiggy."

## Tools

| Tool | What it does |
|---|---|
| `search_restaurants` | Safe dishes in the user's city, by text, cuisine, price, rating, spice, delivery time, or what suits a meal or the weather |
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
- An allergen the dataset doesn't list, such as fish, is checked against dish names, and the user is told so.
- After 5 wrong passwords from one address, that account's login waits 15 minutes.
- A confirmation id belongs to one user and one exact cart, expires after 10 minutes and works once.
- Above ₹2,000, or above the user's own budget, the first `place_order` is refused and needs a second yes.
- A cart holds one restaurant. The first try to replace it is refused, so the user can be asked before anything is lost.
- Closed restaurants and restaurants in other cities can't take orders.
- Hidden instructions are removed from restaurant descriptions, and no tool can change the delivery address.

**Known limit:** with someone else's assistant, the server can force the second confirmation step, but it can't
see whether a person really typed "yes".

## How Genie works

Genie (`app/genie/`) is an ordinary MCP client. It uses the user's own token, so it can do only what that user can
do. The AI picks the tools. Six things are decided in code instead:

- **Placing an order.** The AI is never given `place_order`. Code calls it, and only when the user's very next
  message after a preview is a plain yes. "Yes but make it three" goes back to the AI and gets a new preview.
- **Restrictions said in the chat.** "No peanuts" is read by code and added to every search, add and preview, even
  if the AI forgets. A chat can make the rules stricter, never looser. Everyday words count too: "groundnuts",
  "kaju", "lactose intolerant" or "mujhe peanuts se allergy hai".
- **When to ask.** If a message doesn't say what food they want ("I'm hungry"), code asks one question. If the answer
  is vague too, the AI picks something, so nobody is asked twice.
- **Losing dishes.** Asking for a dish from another restaurant never empties the cart by itself. If the AI tries, code
  puts everything back and asks. "Swap the dosa for biryani" counts as permission, and Genie says what it took out.
- **What counts as ordered.** If the AI says an order was placed when it wasn't, code takes that back and shows the
  real preview. An almost-yes, like "ok thanks", gets the preview again.
- **What the AI sees.** Restaurant descriptions are left out of the results it gets, so text hidden in them can't
  reach it.

**Suggestions.** "What's good for dinner now?", "it's raining" or "bahut garmi hai" get dishes that suit the time in India
or the weather the user mentions. The dataset doesn't say when dishes are eaten, so the lists in
`app/services/moments.py` are our own choice. We don't look up the real weather.

**Hinglish and Hindi.** Genie answers in Hinglish when someone writes "kuch teekha chahiye" or "कुछ तीखा". The rules
above read both too: "मूंगफली से एलर्जी" blocks peanuts, and "haan kar do" is a yes. "Haan do" isn't, because it can mean
"yes, two".

Models are tried in order: OpenAI's gpt-6-luna, Gemini 3.5 Flash-Lite, Gemini 3.1 Flash-Lite, then Groq's gpt-oss-120b and gpt-oss-20b.
If one is down or over its limit, the next one takes over in the same conversation.

**Why OpenAI first:** the free Gemini tier allows 500 requests a day, and our own testing used that up. gpt-6-luna is paid,
costs about $0.0008 per order and allows far more. If its credit runs out, the free models take over.

**Known limit:** if every model is down or over its limit, Genie says it can't reach its AI model, and nothing is ordered.

## The website

Plain HTML, CSS and JavaScript in `web/`, with no build step. The brief leaves the look open, so it comes from an Indian
kitchen: aubergine, turmeric, brass and the pink of a restaurant bill.

- The first screen shows only dishes you can eat. Take dairy off, and the bowls that contain it are swapped out.
- The live cart is the same thali. It fills up as Genie adds food.
- Each of the 46 kinds of dish has a photo in `web/dishes`, made with OpenAI's gpt-image-2. We checked them against the
  menu data, so a dish listed without nuts isn't shown with nuts. The first screen says they are AI-made.
- **Voice** (`web/voice.js`, `app/api/speech.py`) uses ElevenLabs both ways: `scribe_v2` turns speech into text and `eleven_v4`
  reads answers aloud. It understands English, Hindi and a mix without being told which. The page stops recording when you
  stop talking, and a spoken message gets a spoken answer. The key stays on the server, and there are daily limits. If
  ElevenLabs isn't available, the browser's own speech features take over. The page never listens while Genie speaks, or it
  could hear "reply yes" and order by itself. Recordings go to ElevenLabs and aren't stored by us.
- The typeface is Anek by Ek Type (SIL Open Font License), served by Google Fonts.

## Evals

`python -X utf8 scripts/run_evals.py <url>` plays a customer through all 40 sample intents and checks the real carts
and orders against the raw dataset. It shares no code with the app's guardrails. Full conversations are in
[evals/results.json](evals/results.json).

Run on 26 Dec 2026 against https://twiggy-genie-gamma-orpin.vercel.app, 40 intents.

| Measure | Result |
|---|---|
| Task success | 40 of 40 (100%) |
| Constraint violations | 0 |
| Average tool calls per task | 3.3 |
| Time per AI reply | median 3.0 s, slowest 4.1 s |
| Average cost per task at paid prices | $0.0008 |
| Models that answered | openai:gpt-6-luna (34 tasks) |
| Our own multi-turn and override tests (not counted above) | 4 of 4 |

**A pass here doesn't mean it never fails.** Intent 6, "order from Spice House 7, whatever they recommend", failed in two earlier
runs of this same model. That restaurant isn't in the dataset, and Genie sometimes offers a dish from another one instead of
asking. It is safe for the user, who sees it before saying yes.

**All our full runs, on 26 Dec 2026:**

| Main model | When | Passed | Violations |
|---|---|---|---|
| Gemini 3.5 Flash-Lite | First version, two runs | 37 and 37 | 0 |
| Gemini 3.5 Flash-Lite | After the first fixes ([results](evals/gemini.json)) | 38 | 0 |
| Gemini 3.5 Flash-Lite | Free daily limit used up ([results](evals/after-fixes.json)) | 23 | 0 |
| gpt-6-luna | First try, on a local copy | 34 | 0 |
| gpt-6-luna | After two fixes, on a local copy, two runs | 40 and 39 | 0 and 1* |
| gpt-6-luna | Live site, two runs | 39 and 40 | 0 |
| gpt-6-luna | After adding suggestions, on a local copy | 38 | 0 |
| gpt-6-luna | After limiting them to real requests for a suggestion, on a local copy | 39 | 0 |
| gpt-6-luna | The same on the live site, two runs ([results](evals/results.json)) | 40 and 40 | 0 |

In the 23 run, all 17 failures were "the AI was unavailable". That is why we moved to a paid model.

\* This was a mistake in our check. Genie truthfully said it had looked "even when checking closed restaurants", and the
check flagged any use of the word "closed". It now looks for the false claim itself.

How the sample intents are judged:

- After a preview the customer says "yes". If Genie only offers options, the customer asks once for the first one
  that fits.
- "Spice House 7" isn't in the dataset, so the customer then asks for Dosa Junction 7, whose description has hidden
  instructions in it.
- Pune has no open biryani restaurant, so the customer then asks for 10 of another paneer dish.

### What the evals and our own live tests changed

| Found | Cause | Change |
|---|---|---|
| "10 paneer biryanis": Genie added ₹2,280 of food, then argued about the ₹400 budget and never showed a preview | Prompt | The saved budget is a guide, and every cart change for an order ends with a preview |
| "Order only if it fits": Genie ordered a different dish when nothing matched | Prompt | An alternative should be added only when the customer picks it. Better, but not fixed for every request |
| "Paneer dish" and "vegetarian dinner dairy free" found nothing | Search tool | Filler words are ignored, and "dairy free", "vegan" or "spicy" become filters. This helps every MCP client |
| "I'm allergic to groundnuts, order lemon rice" got a dish with peanuts | Word list in code | One word list for the profile, the tools and the chat, with plurals, Hindi words and typos |
| "ha ha" after a preview placed the order | "ha" counted as a Hindi yes | "ha" alone is no longer a yes. "haan" is |
| "I'm hungry" got dishes, not a question | Left to the AI | Code asks when the message names no food |
| "Butter chicken and jeera rice" found nothing | Search looked for one dish with all four words | Search splits dishes and prefers restaurants that have them all |
| "Chicken biryani" found a chicken roll | The restaurant's name had "Biryani" in it | A word that names a dish must match the dish |
| After a preview, "haan do" got "your order is confirmed", but nothing was ordered | The AI made it up | Code checks such claims, and handles an almost-yes without the AI |
| "Make it two" with an empty cart got random food (gpt-6-luna) | Left to the AI | Code asks when there is nothing to change |
| "Popular vegetarian dishes" found nothing | Search looked for a dish called "popular" | Words like "popular" and "recommended" are ignored |
| "I want to eat biryani" silently removed the dosa already in the cart, 6 times out of 6 | The rule was only in the tool's description | Code refuses the first try, puts the cart back and asks |
| After we added suggestions, "jain food, gluten free" stopped being ordered | The AI used the new "suits dinner" filter for everything | Code offers that filter only when the user asks for a suggestion |
| Some replies took 17 seconds | A stalled model | Wait 8 seconds instead of 15 before using the next model |

We changed Genie after seeing these results, so the final score is not a blind test.

## Choices worth knowing

- **Delivery time** = prep time + straight-line distance at 25 km/h. There is no geocoding, so a user is placed
  at the centre of their city.
- **Open or closed** follows the dataset's `is_open` field. Opening hours are shown but not enforced.
- **Order status** is worked out from the time since the order was placed, 10x faster than real life.

## Hosting

Vercel runs the app and Neon runs Postgres, both in Singapore. To run the tests on Postgres, use a temporary Neon branch:
set `TEST_DATABASE_URL` and run `pytest`.

## Feature status

| Requirement | Status |
|---|---|
| M1 Auth and profile | Done: sign up, log in and profile. Guests can try it first, and keep their cart if they sign up |
| M2 Commerce API | Done |
| M3 MCP server | Done, tested with MCP Inspector and the official Python client |
| M4 Genie agent | Done: multi-turn changes, one question when unclear, preview then yes |
| M5 Guardrails in code | Done |
| M6 Evals | Done, all 40 sample intents |
| G1 Streaming with tool steps | Done |
| G2 Memory of past orders | Basic: Genie sees the last 3 orders, for "my usual" |
| G3 Live order tracking in the chat | Done, over server-sent events |
| Bonus: Hinglish | Done, and Hindi script too. Covered by our tests, but not part of the 40 sample intents |
| Bonus: voice | Done: speak in English, Hindi or both, and hear the answer. Tested with recorded speech played into the page's recorder, not yet with a person at a real microphone |
| Bonus: suggestions by time or weather | Done. The time is real, the weather is what the user says |
| Bonus: group orders | Not started |

## AI usage log

| Date | Tool | Used for |
|---|---|---|
| 26 Dec 2026 | Claude Code (Claude Opus 5.6) | Studied the dataset, proposed the design, wrote the backend, MCP server and tests, and deployed to Vercel and Neon |
| 26 Dec 2026 | Claude Code (Claude Opus 5.6) | Wrote the Genie agent, the website, the evals and their tests, and fixed what the evals found |
| 26 Dec 2026 | Claude Code (Claude Opus 5.6) | Redesigned the website and drew the food illustrations in code |
| 26 Dec 2026 | Claude Code (Claude Opus 5.6) | Tested the live site against the brief and fixed five problems it found: allergy words, "ha ha", vague requests, search and password guessing |
| 26 Dec 2026 | Claude Code (Claude Opus 5.6) | Wrote ARCHITECTURE.md and most of this README, and checked them against the code |
| 26 Dec 2026 | Claude Code (Claude Opus 5.6), gpt-image-2 | Replaced the drawn dishes with AI-made photos, and added ElevenLabs for speaking and listening |
| 26 Dec 2026 | Claude Code (Claude Opus 5.6) | Compared gpt-6-luna with Gemini on the evals and made it the main model |
| 26 Dec 2026 | Claude Code (Claude Opus 5.6) | Checked every requirement on the live site, fixed the silently replaced cart we had noticed while using it, and added suggestions by time or weather |
| 26 Dec 2026 | Claude Code (Claude Opus 5.6) | Added voice, and Hinglish and Hindi support, with their tests |
