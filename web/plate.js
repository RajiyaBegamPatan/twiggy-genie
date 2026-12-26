// Draws the food. Every dish is generated here from a short recipe, so the site needs no photos.
// A dish always looks the same, because its randomness is seeded with its name.

const DAIRY = ["dairy"];
/** What the first screen needs to know about each dish. Same facts as data/dishes.json. */
export const FACTS = {
  "Masala Dosa": { type: "veg" }, "Idli Sambar": { type: "veg", jain: true }, "Medu Vada": { type: "veg", jain: true },
  "Paneer Butter Masala": { type: "veg", jain: true, has: DAIRY }, "Veg Hakka Noodles": { type: "veg", has: ["gluten", "soy"] },
  "Chettinad Chicken": { type: "nonveg" }, "Hyderabadi Chicken Biryani": { type: "nonveg" },
  "Prawn Curry": { type: "nonveg", has: ["shellfish"] }, "Egg Biryani": { type: "egg", has: ["egg"] },
  "Rasmalai": { type: "veg", jain: true, has: ["dairy", "tree_nut"] }, "Gulab Jamun": { type: "veg", has: ["dairy", "gluten"] },
  "Dal Makhani": { type: "veg", has: DAIRY }, "Lemon Rice": { type: "veg", jain: true, has: ["peanut"] },
  "Quinoa Salad": { type: "veg", jain: true, has: ["tree_nut"] }, "Veg Dum Biryani": { type: "veg", has: ["tree_nut"] },
  "Schezwan Fried Rice": { type: "veg", has: ["soy"] }, "Sprouts Chaat": { type: "veg", jain: true },
  "Millet Khichdi": { type: "veg", jain: true }, "Jeera Rice": { type: "veg", jain: true }, "Kadai Paneer": { type: "veg", has: DAIRY },
};
const EATS = { veg: ["veg"], jain: ["veg"], eggetarian: ["veg", "egg"], nonveg: ["veg", "egg", "nonveg"] };

/** Only decides which pictures to show. The real safety check runs on the server. */
export function canEat(name, { diet, allergens }) {
  const dish = FACTS[name];
  return EATS[diet].includes(dish.type) && (diet !== "jain" || Boolean(dish.jain)) && !(dish.has ?? []).some((a) => allergens.includes(a));
}

// ---------- drawing tools ----------
function seeded(text) {
  let n = 7;
  for (const c of text) n = (n * 31 + c.charCodeAt(0)) % 2147483647;
  const next = () => (n = (n * 48271) % 2147483647) / 2147483647;
  const r = (min, max) => min + next() * (max - min);
  r.pick = (list) => list[Math.floor(next() * list.length)];
  /** A random point inside a circle of this radius. */
  r.spot = (radius) => { const a = r(0, 6.283), d = Math.sqrt(next()) * radius; return [Math.cos(a) * d, Math.sin(a) * d]; };
  /** Points that don't sit on top of each other. */
  r.spread = (count, radius, gap) => {
    const points = [];
    for (let tries = 0; points.length < count && tries < 600; tries++) {
      const p = r.spot(radius);
      if (points.every((q) => Math.hypot(p[0] - q[0], p[1] - q[1]) > gap)) points.push(p);
    }
    return points;
  };
  return r;
}
let ids = 0;
const f = (n) => n.toFixed(1);
const at = (x, y, turn, inner) => `<g transform="translate(${f(x)} ${f(y)}) rotate(${f(turn)})">${inner}</g>`;
const repeat = (n, make) => Array.from({ length: n }, (_, i) => make(i)).join("");

function pool(light, base, dark) {
  const id = `f${++ids}`;
  return `<radialGradient id="${id}" cx=".42" cy=".36" r=".72"><stop offset="0" stop-color="${light}"/><stop offset=".55" stop-color="${base}"/><stop offset="1" stop-color="${dark}"/></radialGradient><circle r="101" fill="url(#${id})"/>`;
}
const swirls = (r, colours, n = 22) => repeat(n, () => {
  const [x, y] = r.spot(88);
  return at(x, y, r(0, 180), `<ellipse rx="${f(r(10, 30))}" ry="${f(r(4, 11))}" fill="${r.pick(colours)}" opacity="${f(r(0.1, 0.34))}"/>`);
});
const oil = (r, colour, n = 26) => repeat(n, () => {
  const [x, y] = r.spot(92), s = r(1.2, 5);
  return `<circle cx="${f(x)}" cy="${f(y)}" r="${f(s)}" fill="${colour}" opacity=".62"/><circle cx="${f(x - s / 3)}" cy="${f(y - s / 3)}" r="${f(s / 3.4)}" fill="#fff" opacity=".6"/>`;
});
const cube = (r, light, side, dark, s = 17) => {
  const w = r(s * 0.85, s * 1.15), h = r(s * 0.75, s * 1.05);
  return `<rect x="${f(-w)}" y="${f(-h + 5)}" width="${f(w * 2)}" height="${f(h * 2)}" rx="5" fill="#000" opacity=".28"/><rect x="${f(-w)}" y="${f(-h + 2.5)}" width="${f(w * 2)}" height="${f(h * 2)}" rx="5" fill="${side}"/><rect x="${f(-w)}" y="${f(-h)}" width="${f(w * 2)}" height="${f(h * 2 - 2)}" rx="5" fill="${light}"/>`
    + repeat(3, () => `<ellipse cx="${f(r(-w * 0.6, w * 0.6))}" cy="${f(r(-h * 0.6, h * 0.5))}" rx="${f(r(2, 6))}" ry="${f(r(1, 3))}" fill="${dark}" opacity=".4"/>`);
};
const chunk = (r, light, base, dark, s = 21) => {
  const p = Array.from({ length: 7 }, (_, i) => { const a = (i / 7) * 6.283, d = s * r(0.78, 1.15); return [Math.cos(a) * d * 1.2, Math.sin(a) * d * 0.86]; });
  const mid = (a, b) => `${f((a[0] + b[0]) / 2)} ${f((a[1] + b[1]) / 2)}`;
  const path = `M${mid(p[6], p[0])}` + p.map((q, i) => `Q${f(q[0])} ${f(q[1])} ${mid(q, p[(i + 1) % 7])}`).join("") + "Z";
  return `<path d="${path}" fill="#000" opacity=".3" transform="translate(2 5)"/><path d="${path}" fill="${dark}"/><path d="${path}" fill="${base}" transform="translate(-.8 -1.6) scale(.93)"/><path d="${path}" fill="${light}" opacity=".55" transform="translate(-3.5 -5) scale(.55)"/>`
    + repeat(4, () => { const [x, y] = r.spot(s * 0.6); return `<ellipse cx="${f(x)}" cy="${f(y)}" rx="${f(r(1.5, 5))}" ry="${f(r(0.8, 2))}" fill="${dark}" opacity=".6"/>`; });
};
const ball = (size, light, base, dark) => {
  const id = `f${++ids}`;
  return `<radialGradient id="${id}" cx=".36" cy=".3" r=".78"><stop offset="0" stop-color="${light}"/><stop offset=".5" stop-color="${base}"/><stop offset="1" stop-color="${dark}"/></radialGradient><ellipse cx="3" cy="6" rx="${size}" ry="${size}" fill="#000" opacity=".25"/><circle r="${size}" fill="url(#${id})"/><ellipse cx="${-size * 0.34}" cy="${-size * 0.42}" rx="${size * 0.24}" ry="${size * 0.13}" fill="#fff" opacity=".65" transform="rotate(-30)"/>`;
};
const leaf = (r, s = 1) => {
  const g = r.pick(["#4f9a3a", "#3c8431", "#64ad46"]);
  const lobe = "M0 0C-7-3-8-11-3-15C-1-18 1-18 3-15C8-11 7-3 0 0Z";
  return `<g transform="scale(${s})"><path d="M0 0V13" stroke="#2f6e28" stroke-width="1.8" stroke-linecap="round"/>${[-62, 0, 62].map((a) => `<path d="${lobe}" fill="#143d12" opacity=".35" transform="translate(1.5 2.5) rotate(${a})"/><path d="${lobe}" fill="${g}" transform="rotate(${a})"/><path d="M0-1V-12" stroke="#a6d67f" stroke-width=".9" opacity=".7" transform="rotate(${a})"/>`).join("")}</g>`;
};
const leaves = (r, n = 4, radius = 45, s = 1) => r.spread(n, radius, 26).map(([x, y]) => at(x, y, r(0, 360), leaf(r, r(0.85, 1.2) * s))).join("");
const cream = `<path d="M-38 10C-34-22 4-38 28-20C48-4 34 26 8 26C-12 26-20 8-6-2C4-9 16-2 12 8" fill="none" stroke="#7c2d08" stroke-opacity=".22" stroke-width="9" stroke-linecap="round" transform="translate(1 3)"/><path d="M-38 10C-34-22 4-38 28-20C48-4 34 26 8 26C-12 26-20 8-6-2C4-9 16-2 12 8" fill="none" stroke="#fff3dc" stroke-width="6.5" stroke-linecap="round"/>`;
const strip = (r, colour, dark, length = 15) => `<path d="M${-length} 0Q0 ${f(r(-10, 10))} ${length} 0" fill="none" stroke="${dark}" stroke-width="9" stroke-linecap="round" transform="translate(1 2.5)"/><path d="M${-length} 0Q0 ${f(r(-10, 10))} ${length} 0" fill="none" stroke="${colour}" stroke-width="7" stroke-linecap="round"/>`;
const prawn = `<path d="M-19 9C-24-15 12-25 21-4C23 3 17 8 12 4C6-8-9-6-9 10C-10 16-18 16-19 9Z" fill="#000" opacity=".28" transform="translate(2 5)"/><path d="M-19 9C-24-15 12-25 21-4C23 3 17 8 12 4C6-8-9-6-9 10C-10 16-18 16-19 9Z" fill="#ff9a62"/><path d="M-15-3L-7 3M-8-12L-2-4M3-15L5-5M13-12L11-2" stroke="#d9481f" stroke-width="2.6" stroke-linecap="round"/><path d="M-14 11L-22 21M-14 11L-12 23" stroke="#e8602c" stroke-width="4.5" stroke-linecap="round"/>`;
const gloss = `<path d="M-74-38A84 84 0 0 1-22-80" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" opacity=".26"/>`;

// ---------- kinds of dish ----------
function gravy(r, c) {
  const pieces = r.spread(c.pieces ?? 6, 62, c.gap ?? 37).map(([x, y]) => at(x, y, r(0, 180), c.piece(r))).join("");
  const extra = c.strips ? r.spread(6, 72, 30).map(([x, y]) => at(x, y, r(0, 180), strip(r, ...r.pick(c.strips)))).join("") : "";
  return pool(...c.sauce) + swirls(r, c.sauce) + oil(r, c.oil ?? "#ffb14a") + extra + pieces + (c.cream ? cream : "") + leaves(r, c.leaves ?? 3) + gloss;
}
function rice(r, c) {
  const grains = repeat(430, () => {
    const [x, y] = r.spot(98), a = r(0, 3.14), l = r(5, 8.5);
    return `<path d="M${f(x)} ${f(y)}l${f(Math.cos(a) * l)} ${f(Math.sin(a) * l)}" stroke="${r.pick(c.grains)}"/>`;
  });
  const mixed = c.bits ? repeat(c.bitCount ?? 30, () => { const [x, y] = r.spot(86); return at(x, y, r(0, 180), `<rect x="-4" y="-3" width="${f(r(6, 11))}" height="${f(r(4, 7))}" rx="2" fill="${r.pick(c.bits)}"/>`); }) : "";
  const pieces = c.piece ? r.spread(c.pieces ?? 4, 54, 42).map(([x, y]) => at(x, y, r(0, 180), c.piece(r))).join("") : "";
  return `<circle r="101" fill="${c.under}"/><g stroke-width="4.1" stroke-linecap="round">${grains}</g>${mixed}${pieces}${leaves(r, c.leaves ?? 4, 60)}`;
}
function noodles(r, c) {
  const strands = repeat(74, () => {
    const [x, y] = r.spot(76), a = r(-34, 34), b = r(-34, 34);
    const d = `M${f(x - 34)} ${f(y + a / 2)}C${f(x - 12)} ${f(y - 30 + a)} ${f(x + 10)} ${f(y + 30 + b)} ${f(x + 36)} ${f(y + b / 2)}`;
    return `<path d="${d}" stroke="${c.edge}" stroke-width="7.4"/><path d="${d}" stroke="${r.pick(c.strands)}" stroke-width="4.8"/>`;
  });
  const veg = r.spread(15, 80, 19).map(([x, y]) => at(x, y, r(0, 180), strip(r, ...r.pick(c.strips), 10))).join("");
  return `<circle r="101" fill="${c.under}"/><g fill="none" stroke-linecap="round">${strands}</g>${veg}${leaves(r, 3)}`;
}
function balls(r, c) {
  const spots = c.count === 3 ? [[-30, -20], [32, -14], [0, 36]] : r.spread(c.count, 62, c.size * 1.7);
  return pool(...c.sauce) + swirls(r, c.sauce, 12) + spots.map(([x, y]) => at(x, y, 0, ball(c.size, ...c.ball) + (c.top ? c.top(r) : ""))).join("") + (c.leaves ? leaves(r, c.leaves) : "") + gloss;
}
function salad(r, c) {
  const bits = repeat(c.count ?? 190, () => { const [x, y] = r.spot(94), s = r(...(c.size ?? [4, 8])), colour = r.pick(c.bits); return `<ellipse cx="${f(x + 1)}" cy="${f(y + 2.5)}" rx="${f(s)}" ry="${f(s * 0.75)}" fill="#000" opacity=".2"/><ellipse cx="${f(x)}" cy="${f(y)}" rx="${f(s)}" ry="${f(s * 0.75)}" fill="${colour}"/><ellipse cx="${f(x - s / 4)}" cy="${f(y - s / 4)}" rx="${f(s / 3)}" ry="${f(s / 5)}" fill="#fff" opacity=".4"/>`; });
  const red = c.piece ? r.spread(c.pieces ?? 6, 66, 32).map(([x, y]) => at(x, y, r(0, 180), c.piece(r))).join("") : "";
  return `<circle r="101" fill="${c.under}"/>${bits}${red}${leaves(r, c.leaves ?? 7, 72)}`;
}
function dosa(r) {
  const id = `f${++ids}`;
  // A long, thin roll, open at the right-hand end.
  const shape = "M-112-6C-112-20-100-25-84-25L88-27C106-27 112-14 112 0C112 15 105 26 88 26L-84 24C-102 24-112 12-112-6Z";
  const lace = repeat(120, () => `<ellipse cx="${f(r(-104, 92))}" cy="${f(r(-21, 21))}" rx="${f(r(2, 9))}" ry="${f(r(0.8, 2.6))}" fill="${r.pick(["#8a4310", "#a9591a", "#ffe6ae", "#c97a28"])}" opacity="${f(r(0.2, 0.6))}"/>`);
  return `<linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#d98d34"/><stop offset=".22" stop-color="#ffdc94"/><stop offset=".55" stop-color="#e59c3c"/><stop offset=".85" stop-color="#b9651a"/><stop offset="1" stop-color="#7c3f0f"/></linearGradient><clipPath id="${id}c"><path d="${shape}"/></clipPath>
    <g transform="rotate(-24)"><path d="${shape}" fill="#2a1206" opacity=".4" transform="translate(-3 13)"/><path d="${shape}" fill="url(#${id})"/><g clip-path="url(#${id}c)">${lace}<path d="M-112 12C-40 4 40 9 100 2" fill="none" stroke="#7b3c0d" stroke-width="2.4" opacity=".65"/><path d="M-104-15H84" stroke="#fff4d2" stroke-width="4" stroke-linecap="round" opacity=".45"/></g>
    <ellipse cx="98" rx="13" ry="25" fill="#8c4a14"/><ellipse cx="99" rx="10" ry="20.5" fill="#f2c06a"/><path d="M99-13C106-13 107 11 99 12C93 12 93-5 98-5C102-5 102 5 99 5" fill="none" stroke="#9b5619" stroke-width="2.6"/><ellipse cx="97" cy="3" rx="4" ry="8" fill="#f7cf3c" opacity=".7"/></g>`;
}
function flat(r, c) {
  const spots = repeat(46, () => { const [x, y] = r.spot(78); return `<ellipse cx="${f(x)}" cy="${f(y)}" rx="${f(r(3, 11))}" ry="${f(r(2, 7))}" fill="${r.pick(["#7a3f10", "#a4611f", "#c98a3c"])}" opacity="${f(r(0.25, 0.6))}"/>`; });
  return `<circle r="101" fill="${c.under}"/><circle r="86" cx="2" cy="6" fill="#000" opacity=".25"/>${pool("#ffe3a8", "#eebb69", "#c98836").replace('r="101"', 'r="86"')}${spots}${c.top?.(r) ?? ""}`;
}
function slabs(r, c) {
  return `<circle r="101" fill="${c.under}"/>` + [[-34, -30, 12], [36, -24, -14], [-26, 38, -8], [40, 40, 16]].map(([x, y, a]) => at(x, y, a, cube(r, ...c.slab, 29) + repeat(c.nuts ? 11 : 6, () => `<ellipse cx="${f(r(-22, 22))}" cy="${f(r(-20, 18))}" rx="${f(r(2.5, 6))}" ry="${f(r(2, 4))}" fill="${r.pick(c.specks)}"/>`))).join("");
}

// ---------- recipes ----------
const paneer = (r) => cube(r, "#fff4dc", "#e3c493", "#d99a52");
const chicken = (r) => chunk(r, "#e9a05c", "#b9622b", "#6d2f12");
const mutton = (r) => chunk(r, "#b0653c", "#7b3719", "#431a0b");
const peanut = (r) => at(0, 0, r(0, 180), `<ellipse cx="1" cy="3" rx="7" ry="4.6" fill="#000" opacity=".25"/><ellipse rx="7" ry="4.6" fill="#e0a761"/><path d="M-5 0H5" stroke="#b1743a" stroke-width="1"/>`);
const tomato = (r) => cube(r, "#e2452c", "#a92a18", "#ff8c6a", 8);
const eggHalf = `<ellipse cx="2" cy="5" rx="21" ry="17" fill="#000" opacity=".25"/><ellipse rx="21" ry="17" fill="#fffaf0"/><circle r="10" fill="#f6a81c"/><circle cx="-3" cy="-3" r="3.4" fill="#ffd36b"/>`;
const GREENS = [["#5aa53c", "#2f6b22"], ["#e5452b", "#9c2413"], ["#f6b22d", "#b97612"]];
const SAFFRON = ["#fff6de", "#fdf0cd", "#f9dc92", "#f4b63e", "#ee9a26", "#fffaf0"];
const WHITE = ["#ffffff", "#fbf7ee", "#f1ebdc", "#fffdf7"];
const ORANGE = ["#f39a45", "#e0702a", "#a8420f"];

const RECIPES = {
  "Paneer Butter Masala": (r) => gravy(r, { sauce: ORANGE, piece: paneer, cream: true }),
  "Butter Chicken": (r) => gravy(r, { sauce: ["#f08d3f", "#d9602a", "#9c380e"], piece: chicken, cream: true }),
  "Kadai Paneer": (r) => gravy(r, { sauce: ["#d05a2a", "#a93a18", "#6b1f0b"], piece: paneer, strips: GREENS }),
  "Chilli Paneer": (r) => gravy(r, { sauce: ["#a83a1c", "#7c2412", "#451007"], piece: paneer, strips: GREENS }),
  "Dal Makhani": (r) => gravy(r, { sauce: ["#8d4a2a", "#642d18", "#3b160b"], pieces: 26, gap: 15, piece: () => `<ellipse cx="1" cy="2.5" rx="8" ry="5" fill="#000" opacity=".3"/><ellipse rx="8" ry="5" fill="#8a4128"/><ellipse cx="-2" cy="-1.5" rx="3" ry="1.4" fill="#d79a76" opacity=".7"/>`, cream: true }),
  "Chettinad Chicken": (r) => gravy(r, { sauce: ["#9b4b20", "#6f2d12", "#3f1506"], piece: chicken, oil: "#e8862c", leaves: 5 }),
  "Rogan Josh": (r) => gravy(r, { sauce: ["#b8361f", "#8b1f12", "#4f0d07"], piece: mutton, oil: "#ff7a3a" }),
  "Prawn Curry": (r) => gravy(r, { sauce: ["#f7b24a", "#e08a2b", "#a65612"], piece: () => prawn, gap: 40 }),
  "Crab Masala": (r) => gravy(r, { sauce: ["#cf5a26", "#a33a14", "#631d07"], piece: () => prawn, gap: 40, leaves: 5 }),
  "Kung Pao Chicken": (r) => gravy(r, { sauce: ["#a34a1e", "#742c10", "#421505"], piece: chicken, strips: GREENS }) + r.spread(9, 72, 20).map(([x, y]) => at(x, y, 0, peanut(r))).join(""),
  "Chole Bhature": (r) => balls(r, { sauce: ["#b06a34", "#83441d", "#4d230c"], count: 22, size: 11, ball: ["#f8d79a", "#d99f55", "#9c6227"], leaves: 3 }),
  "Pav Bhaji": (r) => gravy(r, { sauce: ["#ea6a35", "#c9441d", "#84230b"], pieces: 1, piece: (q) => cube(q, "#fff0a8", "#efc95a", "#ffe07a", 15), leaves: 5 }),
  "Veg Thali": (r) => gravy(r, { sauce: ["#fbd05a", "#eaa92b", "#a96d10"], pieces: 5, piece: (q) => strip(q, "#c23a1c", "#6f1b0a"), oil: "#fff0a0", leaves: 5 }),
  "Millet Khichdi": (r) => rice(r, { under: "#c98f2b", grains: ["#f8d673", "#eebc49", "#dca132", "#fbe39a"], bits: ["#5aa53c", "#e2572d", "#fff1c4"], leaves: 3 }),
  "Hyderabadi Chicken Biryani": (r) => rice(r, { under: "#b06f22", grains: SAFFRON, piece: chicken, bits: ["#7a3512", "#93481c"], bitCount: 18 }),
  "Mutton Biryani": (r) => rice(r, { under: "#a4611f", grains: SAFFRON, piece: mutton, bits: ["#7a3512", "#93481c"], bitCount: 18 }),
  "Egg Biryani": (r) => rice(r, { under: "#b06f22", grains: SAFFRON, piece: () => eggHalf, pieces: 3, bits: ["#7a3512"], bitCount: 14 }),
  "Paneer Biryani": (r) => rice(r, { under: "#b06f22", grains: SAFFRON, piece: paneer, bits: ["#7a3512"], bitCount: 14 }),
  "Veg Dum Biryani": (r) => rice(r, { under: "#b06f22", grains: SAFFRON, bits: ["#5aa53c", "#ef7a2a", "#7a3512"], bitCount: 34, leaves: 6 }),
  "Jeera Rice": (r) => rice(r, { under: "#d9ccb0", grains: WHITE, bits: ["#7a4a22"], bitCount: 24 }),
  "Lemon Rice": (r) => rice(r, { under: "#d6a21c", grains: ["#ffe267", "#fbd243", "#fff0a0", "#f3c02c"], leaves: 5 }) + r.spread(10, 76, 22).map(([x, y]) => at(x, y, 0, peanut(r))).join(""),
  "Egg Fried Rice": (r) => rice(r, { under: "#c79a58", grains: ["#fff3d6", "#f6e0ae", "#ecca84"], bits: ["#ffd44d", "#5aa53c", "#ef7a2a", "#ffd44d"], bitCount: 52, leaves: 2 }),
  "Schezwan Fried Rice": (r) => rice(r, { under: "#9c3414", grains: ["#f5a05a", "#e9793a", "#d85a26", "#fbc184"], bits: ["#5aa53c", "#c5281a", "#ffd9a0"], bitCount: 44, leaves: 3 }),
  "Rava Upma": (r) => rice(r, { under: "#d8b878", grains: ["#fff1cf", "#f8e2ae", "#efcf8d"], bits: ["#5aa53c", "#ef7a2a"], bitCount: 26, leaves: 5 }),
  "Veg Hakka Noodles": (r) => noodles(r, { under: "#8a4d17", edge: "#a4601f", strands: ["#fbd487", "#f4bf63", "#e7a645"], strips: GREENS }),
  "Gulab Jamun": (r) => balls(r, { sauce: ["#f7c566", "#dd9430", "#9a5a12"], count: 3, size: 33, ball: ["#c9642c", "#87340f", "#421303"], top: () => `<path d="M-6-6l5 3M2-9l4 4M-2 3l5-1" stroke="#9ccc55" stroke-width="3" stroke-linecap="round"/>` }),
  "Rasmalai": (r) => balls(r, { sauce: ["#fffbe8", "#fbedbb", "#e4c877"], count: 3, size: 33, ball: ["#fffef6", "#fdf1c8", "#e2c57c"], top: (q) => repeat(7, () => at(q(-14, 14), q(-12, 12), q(0, 180), `<rect x="-3.5" y="-1.3" width="7" height="2.8" rx="1.2" fill="${q.pick(["#8fbf4a", "#6fa336", "#d9482a", "#f0a11e"])}"/>`)) }),
  "Veg Manchurian": (r) => balls(r, { sauce: ["#8d3c1a", "#5f210c", "#331004"], count: 8, size: 20, ball: ["#d0713a", "#8f3a16", "#4d1905"], leaves: 5 }),
  "Fruit Custard": (r) => balls(r, { sauce: ["#fff4c4", "#fce08a", "#dcae42"], count: 14, size: 12, ball: ["#ff9a86", "#d9364a", "#8d1230"] }),
  "Idli Sambar": (r) => balls(r, { sauce: ["#ee9a3c", "#cc6a1c", "#8a3d0b"], count: 3, size: 35, ball: ["#ffffff", "#f8f4ea", "#cfc6b4"], leaves: 3 }),
  "Medu Vada": (r) => balls(r, { sauce: ["#fbfdf4", "#e9efdb", "#bcc7a5"], count: 3, size: 35, ball: ["#f5c06a", "#c97a27", "#7c3f0d"], top: () => `<circle r="9" fill="#6d3a10"/><circle r="9" cy="2" fill="#dfe6cf"/>`, leaves: 3 }),
  "Quinoa Salad": (r) => salad(r, { under: "#a9813f", bits: ["#f3e2b6", "#e6cf93", "#fbf1d2", "#d8b56e", "#a54b2a"], count: 330, size: [2.6, 4.6], piece: tomato, leaves: 8 }),
  "Paneer Tikka Salad": (r) => salad(r, { under: "#4b7f2c", bits: ["#7dbb4b", "#5f9f38", "#93cc60", "#e2452c"], piece: (q) => cube(q, "#f6b35a", "#c9702a", "#7d2f0c", 14), pieces: 5 }),
  "Sprouts Chaat": (r) => salad(r, { under: "#7d8b34", bits: ["#cfd97a", "#b3c556", "#e6e8a8", "#9ab043"], piece: tomato, leaves: 6 }),
  "Bhel Puri": (r) => salad(r, { under: "#b9792c", bits: ["#ffe9b4", "#f7d17e", "#fff4d3", "#d08a36", "#8d2f12"], piece: tomato, leaves: 6 }),
  "Grilled Chicken Bowl": (r) => salad(r, { under: "#5c8a35", bits: ["#8bc454", "#6cab40", "#f3e2b6", "#e2452c"], piece: chicken, pieces: 4, leaves: 4 }),
  "Pani Puri": (r) => balls(r, { sauce: ["#8fb04a", "#5f8428", "#33510f"], count: 7, size: 24, ball: ["#ffe2a0", "#e4a646", "#9c5f18"], leaves: 3 }),
  "Vada Pav": (r) => balls(r, { sauce: ["#e2583a", "#a92f1a", "#5f1409"], count: 3, size: 36, ball: ["#ffd792", "#dd9640", "#8d4f14"], leaves: 2 }),
  "Dabeli": (r) => balls(r, { sauce: ["#b5442c", "#83251a", "#4b0f0b"], count: 3, size: 36, ball: ["#ffd792", "#d98d3a", "#874a12"], leaves: 3 }),
  "Fish Fry": (r) => gravy(r, { sauce: ["#7dae4d", "#4f8a30", "#2c5a19"], pieces: 4, gap: 46, piece: (q) => chunk(q, "#f7b45c", "#d3742a", "#7f360e", 30), leaves: 4 }),
  "Aloo Paratha": (r) => flat(r, { under: "#8a5a22", top: (q) => cube(q, "#fff0a8", "#efc95a", "#ffe07a", 14) }),
  "Chicken Kathi Roll": (r) => dosa(r) + leaves(r, 3, 40),
  "Masala Dosa": dosa,
  "Mysore Masala Dosa": (r) => dosa(r) + r.spread(9, 46, 13).map(([x, y]) => `<circle cx="${f(x)}" cy="${f(y * 0.5)}" r="3" fill="#c8321f" opacity=".75"/>`).join(""),
  "Chocolate Brownie": (r) => slabs(r, { under: "#f3dcc0", slab: ["#6b3720", "#351509", "#8d5334"], specks: ["#2a0f06", "#8a5231"] }),
  "Peanut Chikki": (r) => slabs(r, { under: "#f6e3bd", slab: ["#c9782a", "#7f430f", "#eba552"], specks: ["#f3cf94", "#e8b56c", "#dba05a"], nuts: true }),
};
const ON_THE_PLATE = new Set(["Masala Dosa", "Mysore Masala Dosa", "Chicken Kathi Roll"]); // served without a bowl

/** "Masala Dosa (Large)" -> "Masala Dosa" */
const baseName = (name) => name.replace(/ \(.*/, "");

/** One serving, seen from above, in its brass bowl. */
export function serving(name) {
  const dish = baseName(name);
  const bowl = document.createElement("span");
  bowl.className = ON_THE_PLATE.has(dish) ? "bowl open" : "bowl";
  bowl.ariaHidden = "true";
  bowl.innerHTML = `<svg viewBox="-100 -100 200 200">${(RECIPES[dish] ?? RECIPES["Veg Thali"])(seeded(dish))}</svg>`;
  return bowl;
}

const PLACES = 7; // bowls around the rim, plus one in the middle

/** Put these dishes on a thali. Only the places that change are redrawn, so only they move. */
export function setPlate(plate, names) {
  if (!plate.childElementCount) {
    for (let i = 0; i <= PLACES; i++) {
      const place = document.createElement("span");
      place.className = i ? "place" : "place middle";
      const angle = ((i - 1) / PLACES) * 2 * Math.PI - Math.PI / 2;
      place.style.left = i ? `${50 + 32.5 * Math.cos(angle)}%` : "50%";
      place.style.top = i ? `${50 + 32.5 * Math.sin(angle)}%` : "50%";
      place.style.setProperty("--i", i);
      plate.append(place);
    }
  }
  [...plate.children].forEach((place, i) => {
    const name = names[i] ?? "";
    if (place.dataset.dish === name) return;
    place.dataset.dish = name;
    place.replaceChildren(...(name ? [serving(name)] : []));
  });
}

/** Fill a thali with dishes this person can eat. Keeps whatever is already fine, unless asked to start afresh. */
export function safePlate(plate, profile, afresh = false) {
  const now = afresh ? [] : [...plate.children].map((p) => p.dataset.dish);
  const used = new Set(now.filter((name) => name && canEat(name, profile)));
  const spare = Object.keys(FACTS).filter((name) => canEat(name, profile) && !used.has(name));
  const names = Array.from({ length: PLACES + 1 }, (_, i) => (used.has(now[i]) ? now[i] : spare.shift() ?? ""));
  const last = names.findLastIndex(Boolean);
  if (!names[0] && last > 0) [names[0], names[last]] = [names[last], ""]; // never leave the middle empty
  setPlate(plate, names);
}
