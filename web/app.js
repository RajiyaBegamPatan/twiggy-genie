// Genie's web page. Text from the server is always added as text, never as HTML.

import { canEat, safePlate, serving, setPlate } from "./plate.js";
import { canListen, drop, finish, hush, listen, needsLanguage, speak } from "./voice.js";

const $ = (id) => document.getElementById(id);
const rupees = (n) => "₹" + n.toLocaleString("en-IN");

const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const ALLERGENS = { dairy: "dairy", egg: "egg", gluten: "gluten", peanut: "peanuts", shellfish: "shellfish", soy: "soy", tree_nut: "tree nuts" };
const DIETS = { veg: "Vegetarian", jain: "Jain", eggetarian: "Vegetarian and egg", nonveg: "Eats everything" };
// What to say, and which pictures could go with it. The first one this person can eat is shown.
const EXAMPLES = {
  "Something spicy under ₹300": ["Kadai Paneer", "Schezwan Fried Rice", "Millet Khichdi"],
  "Masala dosa for two": ["Masala Dosa", "Idli Sambar"],
  "Get my usual": ["Dal Makhani", "Veg Dum Biryani", "Jeera Rice"],
};
// From this hour in India. The server picks the dishes; see app/services/moments.py.
const MEALS = [
  [0, "What’s good this late at night?", ["Millet Khichdi", "Veg Hakka Noodles", "Idli Sambar"]],
  [5, "What’s good for breakfast now?", ["Idli Sambar", "Aloo Paratha", "Rava Upma"]],
  [11, "What’s good for lunch now?", ["Veg Thali", "Lemon Rice"]],
  [16, "What’s good for a snack now?", ["Vada Pav", "Sprouts Chaat", "Medu Vada"]],
  [19, "What’s good for dinner now?", ["Paneer Butter Masala", "Millet Khichdi", "Veg Hakka Noodles"]],
  [23, "What’s good this late at night?", ["Millet Khichdi", "Veg Hakka Noodles", "Idli Sambar"]],
];
const STAGES = { PLACED: "Placed", ACCEPTED: "Accepted", PREPARING: "Cooking", OUT_FOR_DELIVERY: "On the way", DELIVERED: "Delivered" };
const TOOLS = {
  search_restaurants: "Searching restaurants", get_menu: "Reading the menu", add_to_cart: "Adding to your cart",
  update_cart_item: "Changing your cart", view_cart: "Checking your cart", preview_order: "Preparing a preview",
  place_order: "Placing your order", track_order: "Checking your order", cancel_order: "Cancelling your order",
};

let profile = null;
let chatId = null;
let busy = false;
let stamped = null; // the order whose bill is on show, until the cart changes
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const live = new Map(); // order id -> { source, card }

/** el("p", "small", "Hello", child…) */
function el(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.filter((c) => c !== null && c !== undefined));
  return node;
}
function button(className, label, onClick) {
  const node = el("button", className, label);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

async function api(method, path, body) {
  const response = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    const detail = Array.isArray(data?.detail) ? data.detail.map((d) => d.msg).join(". ") : null;
    const error = new Error(data?.error?.message ?? detail ?? "Twiggy didn't answer. Check your connection and try again.");
    error.status = response.status;
    throw error;
  }
  return data;
}

// ---------- profile and account ----------
for (const box of document.querySelectorAll("[data-allergens]")) {
  for (const [value, label] of Object.entries(ALLERGENS)) {
    const input = el("input");
    Object.assign(input, { type: "checkbox", name: "allergens", value });
    box.append(el("label", "", input, label));
  }
}
for (const select of document.querySelectorAll("select[name=city]")) select.append(...CITIES.map((c) => new Option(c)));

function readProfile(form) {
  const data = new FormData(form);
  return { ...Object.fromEntries(data), allergens: data.getAll("allergens"), budget: Number(data.get("budget")) || null };
}

/** Run a form's action, and show what went wrong next to its button. */
function onSubmit(form, action) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const error = form.querySelector(".error");
    const submit = form.querySelector(".primary");
    error.textContent = "";
    submit.disabled = true;
    try { await action(form); } catch (e) { error.textContent = e.message; } finally { submit.disabled = false; }
  });
}

const isGuest = () => profile.email.endsWith(".invalid");
function showProfile(next) {
  profile = next;
  const avoid = profile.allergens.map((a) => ALLERGENS[a]);
  $("account").hidden = !isGuest();
  $("open-profile").textContent = `${DIETS[profile.diet]}${avoid.length ? ", no " + avoid.join(", ") : ""}, ${profile.city}`;
}

async function enter(next) {
  showProfile(next);
  const cart = await api("GET", "/api/cart");
  const show = () => {
    $("welcome").hidden = true;
    $("app").hidden = $("nav").hidden = false;
    newChat();
    renderBill(cart);
  };
  // The big plate shrinks into the cart, in browsers that can do it.
  if (document.startViewTransition && !calm.matches && !$("welcome").hidden) await document.startViewTransition(show).updateCallbackDone;
  else show();
  const orders = await api("GET", "/api/orders");
  const active = orders.find((o) => !["DELIVERED", "CANCELLED"].includes(o.status));
  if (active) follow(active);
  if (matchMedia("(pointer: fine)").matches) $("message").focus();
}

function leave() {
  quiet();
  for (const { source } of live.values()) source.close();
  live.clear();
  $("welcome").hidden = $("account").hidden = false;
  $("app").hidden = $("nav").hidden = true;
  showSafe();
}

/** The first screen: keep the plate and the count in step with what you've picked. */
let counting = 0;
async function showSafe(event) {
  const chosen = readProfile($("start"));
  safePlate($("hero-plate"), chosen, event?.target.name === "diet");
  const mine = ++counting;
  await new Promise((resolve) => setTimeout(resolve, 120)); // wait for quick clicks to finish
  if (mine !== counting) return;
  try {
    const { safe, total } = await api("POST", "/api/safe-count", { diet: chosen.diet, allergens: chosen.allergens, city: chosen.city });
    if (mine === counting) $("safe-count").replaceChildren(el("b", "", safe.toLocaleString("en-IN")), ` of ${total} dishes open in ${chosen.city} are safe for you`);
  } catch { $("safe-count").textContent = ""; }
}
$("start").addEventListener("change", showSafe);

onSubmit($("start"), async (form) => enter(await api("POST", "/api/auth/guest", readProfile(form))));
onSubmit($("profile-form"), async (form) => {
  showProfile(await api("PUT", "/api/me", readProfile(form)));
  $("profile-dialog").close();
});

$("open-profile").addEventListener("click", () => {
  const form = $("profile-form");
  form.querySelector(".error").textContent = "";
  for (const key of ["name", "address", "city", "diet", "budget"]) form.elements[key].value = profile[key] ?? "";
  for (const box of form.querySelectorAll("[name=allergens]")) box.checked = profile.allergens.includes(box.value);
  $("profile-dialog").showModal();
});

// Until someone types a real address, it is just the city centre, so keep it in step with the city.
$("profile-form").elements.city.addEventListener("change", ({ target }) => {
  const address = $("profile-form").elements.address;
  if (address.value.startsWith("City centre, ")) address.value = `City centre, ${target.value}`;
});

let accountMode = "login";
function openAccount(mode) {
  accountMode = mode;
  const signup = mode === "signup";
  $("profile-dialog").close();
  $("account-form").reset();
  $("account-form").querySelector(".error").textContent = "";
  const guest = $("welcome").hidden;
  $("account-title").textContent = signup ? "Sign up" : "Log in";
  $("account-submit").textContent = signup ? "Create account" : "Log in";
  $("account-switch").textContent = signup ? "I already have an account" : "I’m new here. Sign up";
  $("account-note").textContent = !signup ? (guest ? "You’ll see your account’s own cart, not this guest one." : "") : guest ? "Your cart, orders and chat stay with you."
    : "Your diet, city and budget from the first screen are saved too.";
  for (const label of document.querySelectorAll("[data-signup]")) {
    label.hidden = !signup;
    label.querySelector("input").disabled = !signup; // so logging in doesn't ask for them
  }
  if (signup) {
    $("account-form").elements.name.value = guest && profile.name !== "Guest" ? profile.name : "";
  }
  $("account-form").elements.password.autocomplete = signup ? "new-password" : "current-password";
  if (!$("account-dialog").open) $("account-dialog").showModal();
}
$("account-switch").addEventListener("click", () => openAccount(accountMode === "login" ? "signup" : "login"));
$("open-login").addEventListener("click", () => openAccount("login"));
$("open-signup").addEventListener("click", () => openAccount("signup"));
onSubmit($("account-form"), async (form) => {
  const typed = Object.fromEntries(new FormData(form));
  const signup = accountMode === "signup";
  const guest = $("welcome").hidden;
  const first = readProfile($("start"));
  // The address starts as the city centre. It can be changed in the profile.
  const known = guest ? profile : { ...first, address: `City centre, ${first.city}` };
  const next = signup
    ? await api("POST", "/api/auth/signup", { ...known, ...typed })
    : await api("POST", "/api/auth/login", typed);
  $("account-dialog").close();
  if (signup && guest) { // the same person, now with an account, so the chat goes on
    showProfile(next);
    voiceLine("Your account is ready. Nothing on your plate changed.");
    return;
  }
  leave();
  await enter(next);
});
$("logout").addEventListener("click", async () => {
  await api("POST", "/api/auth/logout");
  $("profile-dialog").close();
  leave();
});
for (const b of document.querySelectorAll("[data-close]")) b.addEventListener("click", () => b.closest("dialog").close());

$("open-connect").addEventListener("click", () => {
  $("mcp-url").value = location.origin + "/mcp";
  $("connect-dialog").showModal();
});
$("make-token").addEventListener("click", async () => {
  const error = $("connect-dialog").querySelector(".error");
  error.textContent = "";
  try {
    const { token } = await api("POST", "/api/me/mcp-token");
    $("mcp-header").value = `Authorization: Bearer ${token}`;
    $("mcp-header").select();
  } catch (e) { error.textContent = e.message; }
});

// ---------- the bill ----------
$("cart-toggle").addEventListener("click", () => {
  const open = $("cart").classList.toggle("open");
  $("cart-toggle").setAttribute("aria-expanded", open);
});

/** Two dosas take two places on the plate. */
const onPlate = (items) => items.flatMap((item) => Array(Math.min(item.quantity, 8)).fill(item.name));

function billLines(items, editable) {
  return el("ul", "", ...items.map((item) => {
    const qty = el("span", "qty");
    if (editable) {
      const less = button("", "−", () => setQuantity(item, item.quantity - 1));
      const more = button("", "+", () => setQuantity(item, item.quantity + 1));
      less.ariaLabel = `One less ${item.name}`;
      more.ariaLabel = `One more ${item.name}`;
      qty.append(less, el("b", "", String(item.quantity)), more);
    } else qty.append(`${item.quantity} × ${rupees(item.unit_price)}`);
    return el("li", "", el("span", "dish", item.name), el("span", "money", rupees(item.line_total)), qty);
  }));
}
const totalLine = (total) => el("p", "total", el("span", "", "Total"), rupees(total));

function renderBill(cart) {
  stamped = null;
  const count = cart.items.reduce((sum, item) => sum + item.quantity, 0);
  setPlate($("cart-plate"), onPlate(cart.items));
  $("cart-title").textContent = cart.restaurant_name ?? "Your plate";
  $("cart-sum").textContent = count ? `${count} ${count === 1 ? "item" : "items"}, ${rupees(cart.total)}` : "Empty";
  if (!count) {
    $("slip").replaceChildren(el("p", "hint", el("b", "", "Your plate is empty"), "Tell Genie what you feel like, and it fills up here."));
    return;
  }
  const order = button("primary", "Preview order", () => send("Preview my order"));
  order.disabled = busy;
  $("slip").replaceChildren(el("div", "paper", el("h3", "", cart.restaurant_name),
    billLines(cart.items, true), totalLine(cart.total), el("p", "", `Arrives in about ${cart.eta_minutes} minutes`), order));
}

async function setQuantity(item, quantity) {
  if (busy) return;
  try { renderBill(await api("PUT", `/api/cart/items/${item.dish_id}`, { quantity })); }
  catch (e) { addGenie().say(e.message); }
}

/** After ordering, the bill stays up with a stamp on it. */
function stampBill(order) {
  stamped = order.order_id;
  const cancelled = order.status === "CANCELLED";
  setPlate($("cart-plate"), onPlate(order.items));
  $("cart-title").textContent = order.restaurant_name;
  $("cart-sum").textContent = cancelled ? "Cancelled" : `Ordered, ${rupees(order.total)}`;
  $("slip").replaceChildren(el("div", "paper", el("h3", "", order.restaurant_name),
    billLines(order.items, false), totalLine(order.total),
    el("p", cancelled ? "stamp off" : "stamp", cancelled ? "Cancelled" : "Ordered"),
    el("p", "", `To ${order.address}`)));
}

// ---------- live order tracking ----------
function follow(order) {
  if (live.has(order.order_id)) return drawTrack(order);
  const card = el("div", "track");
  $("log").append(card);
  const source = new EventSource(`/api/orders/${order.order_id}/live`);
  source.onmessage = (event) => drawTrack(JSON.parse(event.data));
  live.set(order.order_id, { source, card });
  drawTrack(order);
}

function drawTrack(order) {
  const { source, card } = live.get(order.order_id);
  const cancelled = order.status === "CANCELLED";
  const names = Object.keys(STAGES);
  const now = names.indexOf(order.status);
  const title = cancelled ? `Your order from ${order.restaurant_name} was cancelled`
    : order.status === "DELIVERED" ? `${order.restaurant_name} has been delivered. Enjoy!`
    : `Your order from ${order.restaurant_name}`;
  card.replaceChildren(el("h3", "", title));
  if (!cancelled) {
    card.append(el("ol", "", ...names.map((name, i) => el("li", i < now || order.status === "DELIVERED" ? "reached" : i === now ? "now" : "", STAGES[name]))));
  }
  if (order.can_cancel) {
    card.append(button("plain", "Cancel order", async (event) => {
      event.target.disabled = true;
      try { onOrder(await api("POST", `/api/orders/${order.order_id}/cancel`)); }
      catch (e) { addGenie().say(e.message); }
    }));
  }
  if (cancelled || order.status === "DELIVERED") source.close();
  if (!$("log").querySelector(".examples")) scrollDown(); // a new chat should start at the top
}

function onOrder(order) {
  if (order.status === "PLACED" || order.order_id === stamped) stampBill(order);
  follow(order);
}

// ---------- chat ----------
function scrollDown() { $("log").scrollTop = $("log").scrollHeight; }

function newChat() {
  quiet();
  chatId = null;
  for (const { source } of live.values()) source.close();
  live.clear();
  const hour = Number(new Intl.DateTimeFormat("en", { hour: "numeric", hourCycle: "h23", timeZone: "Asia/Kolkata" }).format());
  const [, ask, dishes] = MEALS.findLast(([from]) => from <= hour);
  const examples = Object.entries({ [ask]: dishes, ...EXAMPLES }).map(([text, pictures]) => {
    const b = button("", "", () => send(text));
    const picture = pictures.find((name) => canEat(name, profile));
    b.append(...(picture ? [serving(picture)] : []), text);
    return b;
  });
  $("log").replaceChildren(el("div", "examples", el("h2", "", "What are you hungry for?"), el("div", "", ...examples)));
}
$("new-chat").addEventListener("click", () => { if (!busy) { newChat(); $("message").focus(); } });

/** One answer from Genie: its steps, its words, and quick replies. */
function addGenie() {
  const root = el("div", "genie");
  const steps = el("ul", "steps");
  const rows = new Map();
  let words = null;
  $("log").append(root);
  return {
    root,
    say(text) {
      if (!words) root.append((words = el("p", "says")));
      // Some AI models add **bold** marks even when told not to.
      words.textContent = (words.textContent + text).trimStart().replaceAll("**", "");
    },
    /** Take back the last words, because the server found they weren't true. */
    unsay() { words?.remove(); words = null; },
    /** Dishes Genie suggests, as cards. Their lines in the text would only repeat the cards. */
    offer(dishes) {
      const isListed = (line) => /^\s*([-•*]|\d+[.)])\s/.test(line) && dishes.some((d) => line.includes(d.name));
      if (words) words.textContent = words.textContent.split("\n").filter((line) => !isListed(line)).join("\n").replace(/\n{3,}/g, "\n\n").trim();
      const cards = dishes.map((d) => {
        const spice = ["not spicy", "mild", "medium", "spicy", "very spicy", "fiery"][d.spice_level];
        const card = button("offer", "", () => send(`Order the ${d.name} from ${d.restaurant_name}, ₹${d.price}`));
        const mark = el("span", `mark ${d.veg_type}`);
        mark.role = "img";
        mark.ariaLabel = { veg: "Vegetarian", egg: "Contains egg", nonveg: "Non-vegetarian" }[d.veg_type];
        card.append(serving(d.name), el("span", "name", mark, d.name), el("span", "from", d.restaurant_name),
          el("span", "facts", `${d.eta_minutes} min, ${spice}, rated ${d.rating}`), el("span", "buy", rupees(d.price), el("span", "", "Order")));
        return card;
      });
      root.append(el("div", "offers", ...cards));
    },
    step(event) {
      if (!steps.isConnected) root.append(steps);
      if (words && !words.textContent.trim()) words.remove();
      words = null; // words after a step start a new paragraph
      const row = rows.get(event.step) ?? el("li");
      rows.set(event.step, row);
      row.className = event.state;
      const details = el("details", "", el("summary", "", event.summary ?? TOOLS[event.name] ?? event.name),
        el("code", "", `${event.name} ${JSON.stringify(event.arguments)}`));
      details.open = row.querySelector("details")?.open ?? false;
      row.replaceChildren(details);
      steps.append(row);
    },
  };
}

function setBusy(value) {
  busy = value;
  $("send").disabled = $("new-chat").disabled = $("mic").disabled = value;
  for (const b of document.querySelectorAll("#slip button, .offer")) b.disabled = value;
}

async function send(text, spoken = false) {
  text = text.trim();
  if (!text || busy) return;
  quiet();
  setBusy(true);
  $("log").querySelector(".examples")?.remove();
  for (const old of $("log").querySelectorAll(".replies")) old.remove();
  $("log").append(el("div", "mine", el("p", "", text)));
  const answer = addGenie();
  const waiting = el("p", "says waiting", "Genie is thinking…");
  answer.root.append(waiting);
  scrollDown();

  let finished = false;
  let preview = null;
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, chat_id: chatId }),
    });
    if (!response.ok) throw new Error((await response.json().catch(() => null))?.error?.message ?? "Genie didn't answer. Try again.");
    for await (const event of events(response.body)) {
      if (["text", "tool", "error"].includes(event.type)) waiting.remove();
      if (event.type === "start") chatId = event.chat_id;
      else if (event.type === "text" || event.type === "error") answer.say(event.text);
      else if (event.type === "tool") answer.step(event);
      else if (event.type === "retract") answer.unsay();
      else if (event.type === "suggestions") answer.offer(event.dishes);
      else if (event.type === "cart") renderBill(event.cart);
      else if (event.type === "preview") { preview = event.preview; renderBill(preview.cart); }
      else if (event.type === "order") onOrder(event.order);
      else if (event.type === "done") {
        finished = true;
        const calls = event.tool_calls;
        answer.root.append(el("span", "cost", `${(event.ms / 1000).toFixed(1)} s, ${calls} tool ${calls === 1 ? "call" : "calls"}`));
        if (spoken) readAloud(answer.root, event.language);
        if (event.awaiting_yes) {
          answer.root.append(el("div", "replies",
            button("primary", preview ? `Yes, order for ${rupees(preview.total)}` : "Yes, order it", () => send("Yes")),
            button("plain", "Change something", () => { $("message").focus(); })));
        }
        if (event.asks_to_replace) {
          answer.root.append(el("div", "replies",
            button("primary", "Yes, replace it", () => send("Yes")),
            button("plain", "No, keep my cart", () => send("No, keep my cart"))));
        }
      }
      scrollDown();
    }
    if (!finished) throw new Error("The connection dropped. Check your cart before you try again.");
  } catch (e) {
    waiting.remove();
    if (!finished) answer.say(e instanceof TypeError ? "Can't reach Twiggy. Check your connection and try again." : e.message);
  } finally {
    waiting.remove();
    setBusy(false);
    scrollDown();
  }
}

/** Read "data: {...}" events as they arrive. */
async function* events(body) {
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const parts = buffer.split("\n\n");
    buffer = parts.pop();
    for (const part of parts) if (part.startsWith("data: ")) yield JSON.parse(part.slice(6));
  }
}

const box = $("message");
function submit(spoken = false) {
  if (busy) return;
  const text = box.value;
  box.value = "";
  fitBox();
  send(text, spoken);
}
function fitBox() {
  box.style.height = "";
  if (box.value) box.style.height = box.scrollHeight + 3 + "px";
}
$("composer").addEventListener("submit", (event) => { event.preventDefault(); quiet(); submit(); });
box.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); quiet(); submit(); }
});
box.addEventListener("input", () => { quiet(); fitBox(); });

// ---------- voice ----------
const VOICES = { "en-IN": "English", "hi-IN": "Hindi" };
let voice = navigator.languages.some((l) => l.startsWith("hi")) ? "hi-IN" : "en-IN";
try { voice = localStorage.getItem("voice") ?? voice; } catch { /* storage can be turned off */ }
$("mic").hidden = !canListen();

/** The line above the message box. It says what the microphone or speaker is doing. */
function voiceLine(text = "", label = "", action = null) {
  $("voice-text").textContent = text;
  $("voice-action").textContent = label;
  $("voice-action").hidden = !label;
  $("voice-action").onclick = action;
}

/** Stop listening and speaking. */
function quiet() {
  drop();
  hush();
  $("mic").ariaPressed = "false";
  voiceLine();
}

function startListening(draft = box.value.trim(), first = "") {
  const show = (words) => { box.value = [draft, words].filter(Boolean).join(" "); fitBox(); };
  const other = voice === "en-IN" ? "hi-IN" : "en-IN";
  $("mic").ariaPressed = "true";
  if (needsLanguage()) {
    voiceLine(`${first}Listening in ${VOICES[voice]}…`, `Speak ${VOICES[other]}`, () => {
      voice = other;
      try { localStorage.setItem("voice", voice); } catch { /* storage can be turned off */ }
      show("");
      startListening(draft);
    });
  } else voiceLine("Listening… Speak English, Hindi or both", "Done", finish);
  listen(voice, {
    onWords: show,
    onThinking: () => { $("mic").ariaPressed = "false"; voiceLine("Working out what you said…", "Cancel", quiet); },
    onEnd: ({ words, problem, again }) => {
      if (again) return startListening(draft, "Sorry, please say that again. ");
      $("mic").ariaPressed = "false";
      voiceLine(problem);
      if (words) submit(true);
    },
  });
}
$("mic").addEventListener("click", () => { if ($("mic").ariaPressed === "true") finish(); else startListening(); });

/** Someone who speaks gets a spoken answer: Genie's words, then the dishes on the cards. */
function readAloud(answer, language) {
  const said = [...answer.querySelectorAll(".says")].map((p) => p.textContent);
  const dishes = [...answer.querySelectorAll(".offer")].map((card) =>
    ["name", "from"].map((part) => card.querySelector(`.${part}`).textContent).join(", ") + `, ${card.querySelector(".buy").firstChild.textContent}.`);
  speak([...said, ...dishes].join("\n"), language === "hinglish" ? "hi-IN" : "en-IN",
    () => voiceLine("Genie is speaking, in an AI voice…", "Stop", quiet), () => voiceLine());
}

// ---------- start ----------
$("hero-plate").classList.add("first-look");
setTimeout(() => $("hero-plate").classList.remove("first-look"), 1400);
try { await enter(await api("GET", "/api/me")); }
catch (e) { leave(); if (e.status !== 401) $("start").querySelector(".error").textContent = e.message; }
