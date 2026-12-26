/**
 * Voice-remark transcript flow (pure logic, unit-tested).
 *
 * idle -> listening -> review (editable) -> saved | queued
 *            |  ^            |
 *            +--+  retry     +-- edit (manual correction, always allowed)
 * Recognition failure / unavailable -> manual entry (never blocked).
 * The transcript is saved exactly as the inspector reviewed it;
 * nothing here translates or rewrites it.
 */
import type { Locale } from '../i18n';

export type VoicePhase =
  | 'idle' | 'listening' | 'review' | 'saving' | 'saved' | 'queued' | 'error';
export type VoiceSource = 'VOICE' | 'MANUAL';

export interface VoiceRemarkState {
  phase: VoicePhase;
  /** Language the inspector is speaking/typing in (may differ from UI). */
  language: Locale;
  /** Interim (not yet final) recognition text, display only. */
  interim: string;
  /** Editable transcript the inspector reviews before save. */
  transcript: string;
  source: VoiceSource;
  errorCode: 'unavailable' | 'permission' | 'recognition' | 'save' | null;
}

export function initialVoiceState(language: Locale): VoiceRemarkState {
  return { phase: 'idle', language, interim: '', transcript: '',
           source: 'MANUAL', errorCode: null };
}

export type VoiceAction =
  | { type: 'setLanguage'; language: Locale }
  | { type: 'startListening' }
  | { type: 'interim'; text: string }
  | { type: 'final'; text: string }
  | { type: 'stopListening' }
  | { type: 'edit'; text: string }
  | { type: 'recognitionError'; errorCode: VoiceRemarkState['errorCode'] }
  | { type: 'saveStarted' }
  | { type: 'saved' }
  | { type: 'queuedOffline' }
  | { type: 'saveFailed' }
  | { type: 'reset'; language: Locale };

export function voiceReducer(
  state: VoiceRemarkState, action: VoiceAction,
): VoiceRemarkState {
  switch (action.type) {
    case 'setLanguage':
      // Changing speaking language never discards typed/recognized text.
      return { ...state, language: action.language };
    case 'startListening':
      return { ...state, phase: 'listening', interim: '', errorCode: null };
    case 'interim':
      return state.phase === 'listening'
        ? { ...state, interim: action.text } : state;
    case 'final': {
      // Append final segment to whatever the inspector already has,
      // with a single separating space; existing text is preserved.
      const segment = action.text.trim();
      const transcript = segment
        ? (state.transcript.trim()
            ? `${state.transcript.trimEnd()} ${segment}` : segment)
        : state.transcript;
      return { ...state, phase: 'review', interim: '', transcript,
               source: 'VOICE' };
    }
    case 'stopListening':
      return { ...state, phase: state.transcript ? 'review' : 'idle',
               interim: '' };
    case 'edit':
      // Manual correction always available, in every phase except saving.
      if (state.phase === 'saving') return state;
      return { ...state, transcript: action.text,
               phase: state.phase === 'listening' ? 'listening' : 'review',
               source: state.source === 'VOICE' ? 'VOICE' : 'MANUAL' };
    case 'recognitionError':
      // Fall back to manual entry; keep any text already present.
      return { ...state, phase: 'error', interim: '',
               errorCode: action.errorCode };
    case 'saveStarted':
      return canSave(state) ? { ...state, phase: 'saving' } : state;
    case 'saved':
      return { ...state, phase: 'saved', interim: '', errorCode: null };
    case 'queuedOffline':
      return { ...state, phase: 'queued', interim: '', errorCode: null };
    case 'saveFailed':
      return { ...state, phase: 'review', errorCode: 'save' };
    case 'reset':
      return initialVoiceState(action.language);
    default:
      return state;
  }
}

export function canSave(state: VoiceRemarkState): boolean {
  return state.transcript.trim().length > 0
    && state.phase !== 'listening' && state.phase !== 'saving';
}

/** Payload sent to POST /inspections/{id}/voice-remarks. Transcript is
 * sent verbatim (no trim/translate) — server validates non-blank. */
export function voiceRemarkPayload(
  state: VoiceRemarkState, checkpointId: string, clientMutationId: string,
) {
  return {
    checkpoint_id: checkpointId,
    transcript: state.transcript,
    language_code: state.language,
    source: state.source,
    client_mutation_id: clientMutationId,
    client_created_at: new Date().toISOString(),
  };
}
