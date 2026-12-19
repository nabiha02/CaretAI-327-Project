import type { SpeechRecognitionConstructor } from "../types";

export type AssistantLanguage = "en" | "bn";

const RECOGNITION_LANG: Record<AssistantLanguage, string> = { en: "en-US", bn: "bn-BD" };
const BENGALI = /[\u0980-\u09FF]/;

type SpeechWindow = typeof window & { SpeechRecognition?: SpeechRecognitionConstructor; webkitSpeechRecognition?: SpeechRecognitionConstructor };
const recognitionConstructor = () => {
  const speechWindow = window as SpeechWindow;
  return speechWindow.SpeechRecognition || speechWindow.webkitSpeechRecognition;
};

export const canListen = () => Boolean(recognitionConstructor());

const LISTEN_ERRORS: Record<string, string> = {
  "not-allowed": "Microphone permission is blocked. Allow it in your browser settings or type instead.",
  "service-not-allowed": "Microphone permission is blocked. Allow it in your browser settings or type instead.",
  "no-speech": "I didn't hear anything. Tap the microphone and try again.",
  "audio-capture": "No microphone was found. Check your device or type instead.",
  network: "Speech recognition needs an internet connection. Try again or type instead.",
};

/** Listen for one phrase. Returns a function that cancels listening without reporting anything. */
export function listenOnce(
  language: AssistantLanguage,
  handlers: { onResult: (text: string) => void; onError: (message: string) => void; onEnd: () => void },
): () => void {
  const Recognition = recognitionConstructor();
  if (!Recognition) {
    handlers.onError("Voice input isn't supported in this browser. Please type instead.");
    handlers.onEnd();
    return () => undefined;
  }
  const recognition = new Recognition();
  let finished = false;
  const finish = () => { if (!finished) { finished = true; handlers.onEnd(); } };
  recognition.lang = RECOGNITION_LANG[language];
  recognition.continuous = false;
  recognition.interimResults = false;
  recognition.onresult = (event) => {
    const text = Array.from(event.results).filter((result) => result.isFinal).map((result) => result[0].transcript).join(" ").trim();
    if (text) handlers.onResult(text);
  };
  recognition.onerror = (event) => {
    if (event.error !== "aborted") handlers.onError(LISTEN_ERRORS[event.error] ?? "I couldn't hear that. Try again or type instead.");
  };
  recognition.onend = finish;
  try {
    recognition.start();
  } catch {
    handlers.onError("The microphone could not start. Try again or type instead.");
    finish();
  }
  return () => {
    finished = true;
    recognition.onresult = null;
    recognition.onerror = null;
    recognition.onend = null;
    try { recognition.stop(); } catch { /* already stopped */ }
  };
}

let speechEpoch = 0;

export const stopSpeaking = () => {
  speechEpoch += 1;
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
};

/** Say text aloud in the language it is written in; onDone fires once, unless speech was stopped or replaced. */
export function speak(text: string, onDone: () => void): void {
  if (!("speechSynthesis" in window)) { onDone(); return; }
  const synthesis = window.speechSynthesis;
  synthesis.cancel();
  const epoch = ++speechEpoch;
  const bengali = BENGALI.test(text);
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = bengali ? "bn-BD" : "en-US";
  utterance.rate = 0.95;
  const voice = synthesis.getVoices().find((candidate) => candidate.lang.toLowerCase().startsWith(bengali ? "bn" : "en"));
  if (voice) utterance.voice = voice;
  let done = false;
  const finish = () => {
    if (done || epoch !== speechEpoch) return;
    done = true;
    onDone();
  };
  utterance.onend = finish;
  utterance.onerror = finish;
  // Some browsers never fire onend when no voice is installed, so never wait forever.
  window.setTimeout(finish, 4000 + text.length * 90);
  synthesis.speak(utterance);
}

/** Interpret a spoken or typed confirmation. Anything unclear returns null and is never treated as consent. */
export function yesNo(raw: string): "yes" | "no" | null {
  const text = raw.toLowerCase().replace(/’/g, "'").replace(/[.,!?]+/g, " ").replace(/\s+/g, " ").trim();
  const tokens = text.split(" ");
  if (/\b(no|nope|nah|not|don'?t|do not|stop|keep|never ?mind|wrong|incorrect|wait|hold on|actually|cancel that|abort)\b/.test(text)
    || tokens.some((token) => ["না", "নয়", "থাক", "ভুল"].includes(token))) return "no";
  if (/^(yes|yeah|yep|yup|sure|ok|okay|confirm|confirmed|correct|right|go ahead|do it|proceed|please do|delete it|cancel it)\b/.test(text)
    || ["হ্যাঁ", "হ্যা", "হাঁ", "জি", "ঠিক"].includes(tokens[0])) return "yes";
  return null;
}

const CHAT_WORDS = /\b(chat|chatting|text|texting|type|typing|message|messaging)\b|চ্যাট|টাইপ|লিখে|মেসেজ/i;
const VOICE_WORDS = /\b(voice|speak|speaking|talk|talking|audio|mic|microphone|phone)\b|ভয়েস|কণ্ঠ|কথা বল/i;

/** The visit mode the person literally named, or null when neither or both are named. */
export function spokenMode(text: string): "Chat" | "Voice" | null {
  const chat = CHAT_WORDS.test(text);
  const voice = VOICE_WORDS.test(text);
  return chat === voice ? null : chat ? "Chat" : "Voice";
}
