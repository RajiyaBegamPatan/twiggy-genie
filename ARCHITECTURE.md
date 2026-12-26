# Architecture

Twiggy Genie is one Python service with three parts: a commerce API, an MCP server and Genie, a chat agent.
All three use the same functions for carts, orders and safety, so there is one set of rules and no way around it.

**The main idea: the AI suggests, code decides.** The AI turns "something spicy under ₹300" into a search. Whether a
dish is safe, and whether an order is placed, is decided by ordinary code that no prompt can change.

## The parts

```mermaid
flowchart TB
    web["Genie website<br>web/"]
    other["Any AI assistant<br>that supports MCP"]
    llm["AI models<br>OpenAI, then Gemini and Groq"]

    subgraph app["One FastAPI service on Vercel"]
        rest["Commerce API<br>app/api"]
        genie["Genie agent<br>app/genie"]
        mcp["MCP server at /mcp<br>app/mcp_server.py"]
        services["Services and safety rules<br>app/services"]
    end

    db[("Postgres on Neon")]

    web -->|"cart, profile, tracking"| rest
    web -->|"chat"| genie
    genie <-->|"which tool next?"| llm
    genie -->|"MCP, with the user's own token"| mcp
    other -->|"MCP, with a bearer token"| mcp
    rest --> services
    mcp --> services
    services --> db
```

| Folder | Job |
|---|---|
| `app/services/` | All business rules: search, cart, orders, delivery times, allergens and diets |
| `app/api/` | REST endpoints. Each one checks the user, then calls a service |
| `app/mcp_server.py` | The MCP tools. Same idea: check the token, then call a service |
| `app/genie/` | The agent: AI loop, prompt, and the decisions made in code |
| `web/` | The website, in plain HTML, CSS and JavaScript |
| `scripts/run_evals.py` | Plays a customer and checks the real orders against the raw dataset |

Genie has no private shortcut. It calls our MCP server the way Claude or Cursor would, but inside the same process, so
there is no extra network trip.

## How an order is placed

```mermaid
sequenceDiagram
    actor User
    participant Genie as Genie (code)
    participant AI as AI model
    participant MCP as MCP server
    participant DB as Postgres

    User->>Genie: "kadai paneer, no peanuts"
    Note over Genie: Code reads "no peanuts" and<br>adds it to every tool call
    Genie->>AI: message, cart and tools (no place_order)
    AI-->>Genie: search_restaurants
    Genie->>MCP: search, avoiding peanut
    MCP-->>Genie: safe dishes only
    AI-->>Genie: add_to_cart, then preview_order
    Genie->>MCP: add_to_cart, preview_order
    MCP->>DB: save the preview
    MCP-->>Genie: confirmation id
    Genie-->>User: items, total and "Shall I place this order?"
    User->>Genie: "yes"
    Note over Genie: Code checks that this is a plain yes.<br>The AI isn't asked
    Genie->>MCP: place_order with the confirmation id
    MCP->>DB: check the id, use it up, save the order
    MCP-->>User: order placed, live tracking starts
```

### Why the confirmation id lives in code

A prompt that says "always ask first" works until the AI forgets it or a restaurant description tells it otherwise. So
`place_order` needs an id that only `preview_order` can create. `place_order` checks that the id:

1. belongs to this user,
2. is less than 10 minutes old,
3. hasn't been used,
4. matches the cart exactly. The preview stores a hash of the dishes, quantities, prices and address, so any change
   makes the id useless.

Then it checks the diet, allergens and restaurant again. If the total is above ₹2,000 or the user's own budget, the
first call is always refused, and only a second call after that refusal can succeed.

Two requests at the same moment still make one order. The cart row is locked, the id can be marked as used only once,
and the database allows one order per confirmation id. We tested this on the live site with four requests at once.

## How Genie decides to ask or act

| Situation | What happens | Decided by |
|---|---|---|
| The message names no food ("I'm hungry") | Ask one question | Code |
| "Make it two" as a first message, with an empty cart | Ask what they want | Code |
| The answer is vague too ("anything") | Pick something, so nobody is asked twice | AI |
| There is something to search for | Search now. Don't ask what the profile already says | AI |
| "What do you suggest?", "it's raining" | Offer dishes for the time or the weather | Code spots it, the AI picks |
| The new dish is from another restaurant | Keep the cart and ask before replacing it | Code |
| "Swap the dosa for biryani" | Replace it, and say what was taken out | Code allows it, the AI does it |
| The user wants to order | Fill the cart, show a preview and wait | AI, but code asks for the yes |
| The next message is a plain yes | Place the order | Code |
| An almost-yes ("ok thanks", "haan do") | Say nothing is ordered yet, and show the preview again | Code |
| "Yes, but make it two" | Not a plain yes: change the cart, then show a new preview | Code sends it to the AI |

At first the AI alone decided when to ask. "I'm hungry" then got a list of dishes instead of a question, so that case
moved into code.

## Safety rules

| Threat | What stops it |
|---|---|
| The AI adds a dish with an allergen | `check_dish()` runs on search, add, quantity changes, preview and place |
| The AI forgets "no peanuts" from the chat | Code reads it and adds it to every search, add and preview. It can only make rules stricter |
| Everyday words: "kaju", "groundnuts", "मूंगफली", "lactose intolerant" | One word list for the profile, the tools and the chat |
| The microphone hears Genie say "reply yes" | The page never listens while Genie speaks |
| An allergen the dataset doesn't list, such as fish | Checked against dish names, and the user is told so |
| Hidden instructions in restaurant descriptions | Genie's AI never receives descriptions. Other assistants get cleaned text. No tool can change the address |
| The AI empties the cart for another restaurant | The server refuses the first try. Genie puts the dishes back and asks |
| An order without a yes | The confirmation id, and Genie's AI never sees `place_order` |
| The AI says "order confirmed" when it isn't | Code notices the claim, removes it and shows the real preview |
| One user reaching another's data | Every query filters by the user who owns the token |
| A leaked database | Passwords are stored as scrypt hashes, and tokens as SHA-256 hashes |
| Password guessing | 5 wrong tries from one address, then a 15 minute wait |

The filter for hidden instructions is only the first layer, because new wording can get past any filter. The rules below
it don't depend on it.

## Data model

```mermaid
erDiagram
    USER ||--o{ AUTH_TOKEN : "logs in with"
    USER ||--|| CART : has
    USER ||--o{ ORDER_PREVIEW : sees
    USER ||--o{ ORDER : places
    USER ||--o{ CHAT_SESSION : has
    RESTAURANT ||--o{ DISH : serves
    RESTAURANT ||--o{ ORDER : receives
    CART ||--o{ CART_ITEM : contains
    DISH ||--o{ CART_ITEM : "is in"
    ORDER_PREVIEW ||--o| ORDER : becomes
    ORDER ||--|{ ORDER_ITEM : contains
    DISH ||--o{ ORDER_ITEM : "is in"

    USER {
        int id PK
        string email UK
        string password_hash "empty for guests"
        string city
        string address
        string diet
        json allergens
        int budget
    }
    AUTH_TOKEN {
        string token_hash UK
        string label "web, mcp or eval"
        datetime expires_at
    }
    RESTAURANT {
        string id PK
        string city
        string cuisine
        float rating
        bool is_open
    }
    DISH {
        string id PK
        string name
        string veg_type
        bool jain_friendly
        json allergens
        int price
        int prep_minutes
    }
    CART {
        int user_id UK
        bool replace_asked "the user can now be asked to empty it"
    }
    ORDER_PREVIEW {
        string id PK "the confirmation id"
        string cart_fingerprint
        int total
        bool needs_second_yes
        datetime expires_at
        datetime used_at
    }
    ORDER {
        string id PK
        string confirmation_id UK
        string address
        int total
        datetime placed_at
        datetime cancelled_at
    }
    ORDER_ITEM {
        string name "copied"
        int unit_price "copied"
        int quantity
    }
```

Three small tables only count things: `login_failures` slows down password guessing, and `spoken_texts` and `recordings` keep
voice within its daily limits.

- **Order items copy the name and price**, so an old order doesn't change when the menu does.
- **Chats are saved on the server**, so a browser can't invent an earlier "yes".
- **Order status isn't stored.** It's worked out from the time since the order was placed.

## Choices and trade-offs

| Choice | Why | What it costs |
|---|---|---|
| One service, not three | One deployment and one set of rules, and Genie reaches MCP without a network trip | The parts can't be scaled separately |
| Status worked out from the clock | Serverless hosting has no process running between requests, and there is no background job to fail | A restaurant can't really delay an order |
| MCP without sessions | Any copy of the server can answer any request | The server can't send messages to a client on its own |
| Search in Python after a database filter | 500 dishes per city is small, and the safety check stays in one place | It would need a proper search index for a much larger menu |
| A small paid AI model, with free ones as backup | It passed the evals, and one provider can fail without stopping Genie | About $0.0008 per order |
| Code reads yes, allergens and vague messages | It gives the same answer every time and can be tested | Unusual wording can be missed. A missed yes only means asking again |
| "Nuts" blocks peanuts and tree nuts | Avoiding too much is the safer mistake | Some safe dishes are hidden |
| The browser's own speech features | No key, no cost, and no audio passes through our server | Firefox has no microphone button, and quality depends on the browser |
| Plain JavaScript | No build step, and every line can be read | More code by hand than with React |
| Travel time from straight-line distance | Needs no map service | It ignores roads and traffic |

## When something fails

- **An AI model is down, slow or over its limit:** Genie waits up to 8 seconds, then tries the next of five models in the
  same conversation. If all fail, it says so and orders nothing.
- **The browser closes in the middle of a reply:** the code keeps going and saves the chat, so a placed order isn't
  forgotten. We haven't tested this on Vercel.
- **The preview expired, or the cart changed in another tab:** Genie shows a new preview instead of ordering.

## Known limits

- With someone else's assistant, the server can force the preview step, but it can't see whether a person typed yes.
- Genie depends on outside AI models. If the paid credit runs out, it falls back to free ones with low daily limits, and
  can become slow or unavailable. The MCP server doesn't use an AI, so it isn't affected.
- Hindi script is read with a word list. The AI understands other Hindi words, but the safety rules don't.
- Addresses aren't looked up on a map. Everyone is placed at the centre of their city.
- Opening hours are shown, but only the dataset's `is_open` value decides whether a restaurant takes orders.

## With more time

1. Run the evals after every change, several times, and report the spread.
2. Add OAuth to the MCP server, so people can connect without copying a token.
3. Learn preferences from all past orders. Genie sees only the last three now.
4. Add group orders.
