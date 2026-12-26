// Voice. ElevenLabs, through our server, turns speech into text and reads answers aloud. It understands
// English, Hindi and a mix of both. The browser's own speech features take over if that isn't available.
// It never listens while it speaks. Otherwise it could hear Genie's own "reply yes" and order food.

const Recogniser = () => window.SpeechRecognition ?? window.webkitSpeechRecognition;
const canRecord = () => Boolean(window.MediaRecorder && navigator.mediaDevices?.getUserMedia);
let recording = true; // false once our server has failed to listen, until the page is reloaded
export const canListen = () => canRecord() || Boolean(Recogniser());
/** The browser's own listening has to be told which language to expect. */
export const needsLanguage = () => !(recording && canRecord());

const PROBLEMS = {
  "not-allowed": "The microphone is blocked. Allow it in your browser’s site settings, or type instead.",
  "service-not-allowed": "The microphone is blocked. Allow it in your browser’s site settings, or type instead.",
  "audio-capture": "No microphone found. You can type instead.",
  "no-speech": "I didn’t hear anything. Tap the microphone and try again.",
  network: "Your browser’s speech service isn’t reachable. You can type instead.",
  unavailable: "Voice isn’t available right now. You can type instead.",
};
const LONGEST_TALK = 20000; // ms
const WAIT_FOR_WORDS = 8000; // give up if nobody has said anything by then
const PAUSE = 1500; // this much quiet after speaking means they have finished

let ear = null; // { stop, abort } while listening

/**
 * Listen to one message. onWords gets what was heard so far, onThinking is called when the talking is over, and
 * onEnd gets { words }, { problem }, or { again: true } when it has to be said again to the browser's own listening.
 */
export function listen(language, { onWords, onThinking, onEnd }) {
  hush();
  drop();
  if (needsLanguage()) browserListen(language, onWords, onEnd);
  else record(onWords, onThinking, onEnd);
}

async function record(onWords, onThinking, onEnd) {
  const request = new AbortController();
  let recorder = null;
  let microphone = null;
  let finished = false;
  const mine = (ear = {
    stop() { finished = true; if (recorder?.state === "recording") recorder.stop(); },
    abort() { request.abort(); close(); },
  });
  const close = () => {
    if (recorder?.state === "recording") recorder.stop();
    microphone?.getTracks().forEach((track) => track.stop());
  };
  const end = (result) => { if (mine === ear) { ear = null; onEnd(result); } };

  try {
    microphone = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
  } catch (error) {
    return end({ problem: PROBLEMS[error.name === "NotFoundError" ? "audio-capture" : "not-allowed"] });
  }
  if (mine !== ear || finished) { close(); return end({ problem: PROBLEMS["no-speech"] }); }

  const pieces = [];
  recorder = new MediaRecorder(microphone, { audioBitsPerSecond: 32000 });
  recorder.ondataavailable = (event) => pieces.push(event.data);
  const stopped = new Promise((resolve) => { recorder.onstop = resolve; });
  recorder.start();
  const spoke = await untilQuiet(microphone, recorder, stopped);
  close();
  await stopped;
  if (mine !== ear) return;
  if (!spoke && !finished) return end({ problem: PROBLEMS["no-speech"] });

  onThinking();
  const tooSlow = setTimeout(() => request.abort(), 12000);
  try {
    const response = await fetch("/api/listen", {
      method: "POST",
      headers: { "Content-Type": recorder.mimeType },
      body: new Blob(pieces),
      signal: request.signal,
    });
    if (!response.ok) throw new Error("not heard");
    const { text } = await response.json();
    if (mine !== ear) return;
    if (/[\p{L}\d]/u.test(text)) { onWords(text); end({ words: text }); }
    else end({ problem: PROBLEMS["no-speech"] });
  } catch {
    if (mine !== ear) return; // cancelled
    recording = false;
    end(Recogniser() ? { again: true } : { problem: PROBLEMS.unavailable });
  } finally { clearTimeout(tooSlow); }
}

/** Resolves when they have finished talking, or the recorder was stopped. True if somebody spoke. */
async function untilQuiet(microphone, recorder, stopped) {
  const context = new AudioContext();
  const meter = context.createAnalyser();
  context.createMediaStreamSource(microphone).connect(meter);
  const wave = new Float32Array(meter.fftSize);
  const began = performance.now();
  let background = Infinity;
  let lastWord = 0;
  while (recorder.state === "recording") {
    await Promise.race([stopped, new Promise((resolve) => setTimeout(resolve, 80))]);
    meter.getFloatTimeDomainData(wave);
    const loudness = Math.sqrt(wave.reduce((sum, x) => sum + x * x, 0) / wave.length);
    const now = performance.now();
    if (loudness > 0) background = Math.min(background, loudness);
    if (loudness > Math.max(0.01, background * 3)) lastWord = now;
    if (lastWord ? now - lastWord > PAUSE : now - began > WAIT_FOR_WORDS) break;
    if (now - began > LONGEST_TALK) break;
  }
  context.close();
  return lastWord > 0;
}

/** The backup: the browser's own listening, in one language. */
function browserListen(language, onWords, onEnd) {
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
