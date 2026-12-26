// Puts photos of the food on a thali.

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

/** "Masala Dosa (Large)" -> "Masala Dosa" */
const baseName = (name) => name.replace(/ \(.*/, "");

/** One serving, seen from above, in its brass bowl. The photos are in web/dishes, one for each dish. */
export function serving(name) {
  const bowl = document.createElement("span");
  bowl.className = "bowl";
  bowl.ariaHidden = "true";
  const photo = new Image();
  photo.alt = "";
  photo.onerror = () => photo.remove(); // an empty bowl looks better than a broken picture
  photo.src = `dishes/${baseName(name).toLowerCase().replaceAll(" ", "-")}.webp`;
  bowl.append(photo);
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
