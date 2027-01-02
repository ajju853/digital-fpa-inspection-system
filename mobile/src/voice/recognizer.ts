/**
 * Speech-recognition abstraction.
 *
 * Implemented today: Web Speech API (`SpeechRecognition` /
 * `webkitSpeechRecognition`) — works in the Expo web build on
 * Chrome/Edge/Safari with en-IN / hi-IN / mr-IN. NOTE: in Chrome the
 * browser vendor's online service processes the audio; that is a
 * browser behaviour, not an upload by this app, and it must be covered
 * by company policy before production use on web
 * (docs/VOICE-REMARKS-RESEARCH.md).
 *
 * Native (Android/iOS): there is NO speech-recognition module in the
 * Expo SDK, and the community module (expo-speech-recognition)
 * contains native code, so it cannot run in Expo Go — it needs a
 * development build + config plugin + microphone/speech permissions.
 * Adding it is a company build decision, so this file deliberately
 * does not import a native module that is not installed (Metro would
 * fail to bundle). On native builds without it, recognition reports
 * `unavailable` and the UI falls back to manual entry + retry.
 * To enable native later: install expo-speech-recognition, add its
 * config plugin to app.json, ship a dev/production build, and
 * implement NativeSpeechRecognizer behind this same interface with
 * requiresOnDeviceRecognition where the device supports it.
 *
 * No audio is recorded, stored or uploaded by this code — only the
 * transcript text leaves the recognizer.
 */
import { Locale, SPEECH_LOCALE } from '../i18n';

export type RecognitionErrorCode = 'unavailable' | 'permission' | 'recognition';

export interface RecognitionHandlers {
  onInterim: (text: string) => void;
  onFinal: (text: string) => void;
  onError: (code: RecognitionErrorCode) => void;
  onEnd: () => void;
}

export interface SpeechRecognizer {
  readonly kind: 'web' | 'native' | 'unavailable';
  isAvailable(): boolean;
  start(language: Locale, handlers: RecognitionHandlers): void;
  stop(): void;
}

class UnavailableRecognizer implements SpeechRecognizer {
  readonly kind = 'unavailable' as const;
  isAvailable(): boolean { return false; }
  start(_language: Locale, handlers: RecognitionHandlers): void {
    handlers.onError('unavailable');
    handlers.onEnd();
  }
  stop(): void { /* nothing running */ }
}

export class WebSpeechRecognizer implements SpeechRecognizer {
  readonly kind = 'web' as const;
  private recognition: any = null;
  /** Session generation: stop()/start() bump it, so a stale
   * onend/onresult/onerror from a stopped session (the browser
   * fires them asynchronously) can never corrupt the next one. */
  private generation = 0;

  private ctor(): any {
    const g: any = globalThis as any;
    return g.SpeechRecognition ?? g.webkitSpeechRecognition ?? null;
  }
  isAvailable(): boolean { return !!this.ctor(); }

  start(language: Locale, handlers: RecognitionHandlers): void {
    const Ctor = this.ctor();
    if (!Ctor) {
      handlers.onError('unavailable');
      handlers.onEnd();
      return;
    }
    this.stop();
    const gen = ++this.generation;
    const rec = new Ctor();
    this.recognition = rec;
    rec.lang = SPEECH_LOCALE[language];
    rec.interimResults = true;
    rec.continuous = false;
    rec.maxAlternatives = 1;
    rec.onresult = (event: any) => {
      if (gen !== this.generation) return; // stale session
      let interim = '';
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        const text = result?.[0]?.transcript ?? '';
        if (result?.isFinal) handlers.onFinal(text);
        else interim += text;
      }
      if (interim) handlers.onInterim(interim);
    };
    rec.onerror = (event: any) => {
      if (gen !== this.generation) return; // stale session
      const err = String(event?.error ?? '');
      handlers.onError(
        err === 'not-allowed' || err === 'service-not-allowed'
          ? 'permission'
          : err === 'language-not-supported' ? 'unavailable'
          : 'recognition');
    };
    rec.onend = () => {
      if (gen !== this.generation) return; // stale session
      // Session over: invalidate it so a late onresult/onerror
      // from this same recognizer is dropped too.
      this.generation += 1;
      if (this.recognition === rec) this.recognition = null;
      handlers.onEnd();
    };
    try {
      rec.start();
    } catch {
      if (gen !== this.generation) return;
      if (this.recognition === rec) this.recognition = null;
      handlers.onError('recognition');
      handlers.onEnd();
    }
  }

  stop(): void {
    // Invalidate the session first, then detach its handlers: the
    // browser may still deliver onend/onresult after stop(), and
    // none of it may reach the (possibly already restarted) UI.
    this.generation += 1;
    const rec = this.recognition;
    this.recognition = null;
    if (!rec) return;
    rec.onresult = null;
    rec.onerror = null;
    rec.onend = null;
    try { rec.stop(); } catch { /* already stopped */ }
  }
}

let cached: SpeechRecognizer | null = null;
/** Best recognizer available in this build/runtime. */
export function getSpeechRecognizer(): SpeechRecognizer {
  if (!cached) {
    const web = new WebSpeechRecognizer();
    cached = web.isAvailable() ? web : new UnavailableRecognizer();
  }
  return cached;
}

/** Test hook: inject a mock recognizer (Jest transcript-flow tests). */
export function setSpeechRecognizerForTest(rec: SpeechRecognizer | null): void {
  cached = rec;
}
