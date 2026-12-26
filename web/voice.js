// Voice, using what the browser already has: speech to text, and reading aloud.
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

/** Read text aloud, sentence by sentence, because Chrome cuts off long ones. */
export function speak(text, language, onStart, onEnd) {
  hush();
  if (!window.speechSynthesis) return;
  const mine = ++speech;
  const voice = speechSynthesis.getVoices().find((v) => v.lang.replace("_", "-") === language);
  const sentences = text
    .replace(/₹\s?(\d+(?:,\d+)*)/g, (_, n) => `${n.replaceAll(",", "")} rupees`)
    .replace(/(\d+) x /g, "$1 ")
    .replace(/[*#•]/g, "")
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
  window.speechSynthesis?.cancel();
}
