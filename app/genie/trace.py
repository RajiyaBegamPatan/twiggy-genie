"""Two views of a tool result: a short one for the AI, and one line for the user."""

import json


def for_ai(name: str, ok: bool, result: dict | str) -> str:
    """Only what the AI needs. Fewer tokens, and restaurant descriptions never reach it at all."""
    if not ok:
        return json.dumps({"refused": result}, ensure_ascii=False)
    if name == "search_restaurants":
        view = {
            "restaurants": [
                {
                    "name": r["name"],
                    "cuisine": r["cuisine"],
                    "rating": r["rating"],
                    "dishes": [_dish(d) for d in r["dishes"]],
                }
                for r in result["results"]
            ],
            "total_dishes": result["total_dishes"],
            "hidden_for_safety": result["hidden_for_safety"],
            "notes": result["notes"],
        }
    elif name == "get_menu":
        view = {
            "restaurant": result["restaurant"]["name"],
            "is_open": result["restaurant"]["is_open"],
            "dishes": [_dish(d) for d in result["dishes"] if d["allowed"]],
            "hidden_for_safety": sum(not d["allowed"] for d in result["dishes"]),
        }
    elif name in ("track_order", "cancel_order"):
        view = {k: v for k, v in result.items() if k not in ("timeline", "address")}
    elif name == "preview_order":
        view = {"shown_to_user": True, "total": result["total"]}
    else:
        view = result
    return json.dumps(view, ensure_ascii=False, separators=(",", ":"))


def _dish(d: dict) -> dict:
    return {
        "id": d["id"],
        "name": d["name"],
        "price": d["price"],
        "type": d["veg_type"],
        "spice": d["spice_level"],
        "eta_minutes": d["eta_minutes"],
        "rating": d["rating"],
    }


def suggested(text: str, found: list[dict], limit: int = 3) -> list[dict]:
    """The dishes this answer offers, so the page can show them as cards.

    A line counts if it has a dish's name and also its price or restaurant, because many
    restaurants sell a dish with the same name.
    """
    picked: list[dict] = []
    for line in text.splitlines():
        matches = [
            d
            for d in found
            if d["name"] in line and (d["restaurant_name"] in line or f"₹{d['price']}" in line)
        ]
        if matches:
            best = max(
                matches,
                key=lambda d: (len(d["name"]), d["restaurant_name"] in line, f"₹{d['price']}" in line),
            )
            if best not in picked:
                picked.append(best)
    return picked[:limit]


def summarise(name: str, arguments: dict, result: dict) -> str:
    if name == "search_restaurants":
        found = result["total_dishes"]
        hidden = sum(result["hidden_for_safety"].values())
        text = f"Found {found} safe {'dish' if found == 1 else 'dishes'}"
        return text + (f", and left out {hidden} for your diet or allergens" if hidden else "")
    if name == "get_menu":
        allowed = sum(d["allowed"] for d in result["dishes"])
        return f"Read the menu of {result['restaurant']['name']}, {allowed} dishes suit you"
    if name in ("add_to_cart", "update_cart_item", "view_cart"):
        count = sum(i["quantity"] for i in result["items"])
        return (
            f"Cart has {count} {'item' if count == 1 else 'items'}, ₹{result['total']}"
            if count
            else "Cart is empty"
        )
    if name == "preview_order":
        return f"Prepared a preview, ₹{result['total']}"
    if name == "place_order":
        return f"Placed order {result['order_id']}"
    return f"Order {result['order_id']} is {result['status'].replace('_', ' ').lower()}"


def plain(refusal: str) -> str:
    """'Error executing tool x: CODE: message' -> 'message'"""
    return refusal.split(": ", 2)[-1] if refusal.startswith("Error executing tool") else refusal


def refusal_summary(refusal: str) -> str:
    if "SECOND_YES_REQUIRED" in refusal:  # its message is written for AI assistants
        return "Held back until you say yes again"
    if "DIFFERENT_RESTAURANT" in refusal:
        return "That dish is from another restaurant"
    return plain(refusal)
