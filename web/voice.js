// Voice. The browser turns speech into text. Our server reads answers aloud with an ElevenLabs voice,
// and the browser's own voice takes over if that isn't available.
// It never listens while it speaks. Otherwise it could hear Genie's own "reply yes" and order food.

const Recogniser = () => window.SpeechRecognition ?? window.webkitSpeechRecognition;
export const canListen = () => Boolean(Recogniser());

const PROBLEMS = {
  "not-allowed": "The microphone is blocked. Allow it in your browser’s site settings, or type instead.",
  "service-not-allowed": "The microphone is blocked. Allow it in your browser’s site settings, or type instead.",
  "audio-capture": "No microphone found. You can type instead.",
  "no-speech": "I didn’t hear anything. Tap the microphone and try again.",
  network: "Your browser’s speech service isn’t reachable. You can type instead.",
};

let ear = null;

/** Listen to one sentence. onEnd gets { words } or { problem }, or {} if it was dropped. */
export function listen(language, onWords, onEnd) {
  hush();
  drop();
  const mine = (ear = new (Recogniser())());
  let words = "";
  let problem = null;
  mine.lang = language;
  mine.interimResults = true;
  mine.onresult = (event) => {
    if (mine !== ear) return;
    words = Array.from(event.results, (r) => r[0].transcript.trim()).join(" ");
    onWords(words);
  };
  mine.onerror = (event) => { problem = PROBLEMS[event.error] ?? "Voice didn’t work this time. You can type instead."; };
  mine.onend = () => {
    if (mine !== ear) return; // dropped, or replaced by a newer one
    ear = null;
    onEnd(problem ? { problem } : words ? { words } : { problem: PROBLEMS["no-speech"] });
  };
  try { mine.start(); } catch { ear = null; onEnd({ problem: PROBLEMS["not-allowed"] }); }
}

/** Stop listening and use what was heard. */
export function finish() { ear?.stop(); }

/** Stop listening and forget what was heard. */
export function drop() {
  const old = ear;
  ear = null;
  old?.abort();
}

let speech = 0;
let player = null;
let asking = null;
const LONGEST = 600; // the most our server reads in one go

/** Say numbers and prices the way people do. */
const sayable = (text) => text
  .replace(/₹\s?(\d+(?:,\d+)*)/g, (_, n) => `${n.replaceAll(",", "")} rupees`)
  .replace(/(\d+) x /g, "$1 ")
  .replace(/[*#•]/g, "");

/** Read text aloud. Nothing plays if hush() is called while the voice is still on its way. */
export async function speak(text, language, onStart, onEnd) {
  hush();
  const mine = ++speech;
  const words = sayable(text).trim();
  try {
    if (words.length > LONGEST) throw new Error("too long");
    const request = (asking = new AbortController());
    const tooSlow = setTimeout(() => request.abort(), 9000);
    const response = await fetch("/api/speech", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: words, language: language.slice(0, 2) }),
      signal: request.signal,
    }).finally(() => clearTimeout(tooSlow));
    if (!response.ok) throw new Error("no voice");
    const sound = await soundFrom(response);
    if (mine !== speech) return URL.revokeObjectURL(sound);
    player = new Audio(sound);
    player.onended = player.onerror = () => { URL.revokeObjectURL(sound); if (mine === speech) onEnd(); };
    await player.play();
    if (mine === speech) onStart();
  } catch {
    if (mine === speech) browserSpeak(words, language, mine, onStart, onEnd);
  }
}

/** An address the page can play from. Where the browser allows it, playing starts before all of it has arrived. */
async function soundFrom(response) {
  const type = "audio/mpeg";
  if (!window.MediaSource?.isTypeSupported(type)) return URL.createObjectURL(await response.blob());
  const source = new MediaSource();
  source.onsourceopen = async () => {
    const buffer = source.addSourceBuffer(type);
    try {
      for (let reader = response.body.getReader(), piece; !(piece = await reader.read()).done;) {
        buffer.appendBuffer(piece.value);
        await new Promise((resolve) => { buffer.onupdateend = resolve; });
      }
    } catch { /* cut off, or stopped: play what has arrived */ }
    if (source.readyState === "open") source.endOfStream();
  };
  return URL.createObjectURL(source);
}

/** The backup voice. Sentence by sentence, because Chrome cuts off long ones. */
function browserSpeak(text, language, mine, onStart, onEnd) {
  if (!window.speechSynthesis) return;
  const voice = speechSynthesis.getVoices().find((v) => v.lang.replace("_", "-") === language);
  const sentences = text
    .split(/(?<=[.!?।])\s+|\n+/)
    .filter((s) => /[\p{L}\d]/u.test(s));
  sentences.forEach((sentence, i) => {
    const line = new SpeechSynthesisUtterance(sentence);
    line.lang = language;
    if (voice) line.voice = voice;
    if (i === 0) line.onstart = () => { if (mine === speech) onStart(); };
    const last = i === sentences.length - 1;
    line.onend = line.onerror = () => { if (last && mine === speech) onEnd(); };
    speechSynthesis.speak(line);
  });
}

export function hush() {
  speech++;
  asking?.abort();
  player?.pause();
  player = null;
  window.speechSynthesis?.cancel();
}
