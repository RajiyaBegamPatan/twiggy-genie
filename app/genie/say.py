"""The messages our code writes, in English and in Hinglish."""

import re

ENGLISH, HINGLISH = "en", "hinglish"

MESSAGES = {
    "vague": (
        "Happy to help! What are you in the mood for: spicy, light, sweet, or a dish you have in mind?",
        "Zaroor! Kya khane ka mann hai: kuch spicy, kuch light, kuch meetha, ya koi khaas dish?",
    ),
    "nothing_to_change": (
        "Your plate is empty, so there's nothing to change yet. What would you like to eat?",
        "Aapki plate abhi khaali hai, isliye badalne ko kuch nahi hai. Kya khaoge?",
    ),
    "no_ai": (
        "I can't reach my AI model right now, so I stopped. Try again in a minute.",
        "Abhi mera AI model nahi chal raha, isliye main ruk gaya. Ek minute baad phir try karo.",
    ),
    "too_long": (
        "That took too many steps, so I stopped. Could you ask for it in a simpler way?",
        "Isme bahut zyada steps lag gaye, isliye main ruk gaya. Thoda simple karke bataoge?",
    ),
    "preview": (
        "{items} from {restaurant}. ₹{total}, arriving in about {minutes} minutes. {reasons}"
        "Shall I place this order? Reply yes, or tell me what to change.",
        "{restaurant} se {items}. Total ₹{total}, lagbhag {minutes} minute mein aa jayega. {reasons}"
        "Order kar doon? Haan bolo, ya batao kya badalna hai.",
    ),
    "placed": (
        "Order placed with {restaurant}. It should arrive in about {minutes} minutes. "
        "You can cancel until they start cooking.",
        "{restaurant} ko order ho gaya. Lagbhag {minutes} minute mein aa jayega. "
        "Khana banna shuru hone tak cancel kar sakte ho.",
    ),
    "second_yes": (
        "Just checking, because it's a bigger order. {reasons}Do you still want it? Reply yes.",
        "Ek baar aur pooch raha hoon, kyunki order bada hai. {reasons}Phir bhi order karna hai? Haan bolo.",
    ),
    "changed": (
        "Something changed since that preview, so here it is again. ",
        "Us preview ke baad kuch badal gaya, isliye phir se dekh lo. ",
    ),
    "not_ordered": (
        "To be clear, nothing is ordered yet. ",
        "Abhi order nahi hua hai. ",
    ),
    "replace": (
        "Your cart has {items} from {restaurant}, and one order can only come from one restaurant. "
        "{dish} is from {other}. Shall I empty your cart and get that instead? Reply yes or no.",
        "Aapke cart mein {restaurant} se {items} hai, aur ek order ek hi restaurant se ho sakta hai. "
        "{dish} {other} se hai. Cart khaali karke wo le loon? Haan ya nahi bolo.",
    ),
    "that_dish": ("What you asked for", "Aapne jo maanga wo"),
    "another": ("another restaurant", "doosre restaurant"),
    "took_out": ("I took out {items}. ", "Maine {items} hata diya. "),
    "kept": ("Okay, I kept your cart as it is. ", "Theek hai, cart waisa hi hai. "),
    "failed": ("I couldn't place that order. {why}", "Main ye order nahi kar paya. {why}"),
}


def say(language: str, key: str, **values) -> str:
    return MESSAGES[key][language == HINGLISH].format(**values)


def reasons_text(language: str, reasons: list[str]) -> str:
    """Why we ask twice. 'The total of ₹900 is above your budget of ₹500. '"""
    if language == HINGLISH:
        amounts = [(re.findall(r"₹(\d+)", reason), "budget" in reason) for reason in reasons]
        reasons = [
            f"Total ₹{total}, aapke ₹{limit} ke budget se zyada hai."
            if budget
            else f"Total ₹{total}, ₹{limit} se zyada hai."
            for (total, limit), budget in amounts
        ]
    return "".join(f"{reason} " for reason in reasons)
