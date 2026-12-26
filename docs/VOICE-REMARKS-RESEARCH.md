# Voice Remarks — Research & Implementation Decision

Status: implemented (transcript flow + backend + offline queue);
native on-device recognition **blocked on a company build decision**
(see §4). No external audio upload, no purchased service.

## 1. Requirement recap

- Mic button at every NG checkpoint; Hindi / Marathi / English
  speech-to-text; editable transcript; inspector reviews/corrects
  before save; remark linked to checkpoint + inspection.
- Manual entry always available; retry; offline draft queueing.
- Backend stores transcript, language code, inspector, timestamp,
  checkpoint, inspection; RBAC + object-level auth; the transcript is
  **never silently translated or altered**.
- Default transcript-only storage; audio only if a company policy
  flag is enabled. No purchased services.

## 2. Options researched (2026-12-26)

| Option | hi/mr | On-device vs cloud | Expo Go | Cost | Verdict |
|---|---|---|---|---|---|
| Web Speech API (`SpeechRecognition`/`webkitSpeechRecognition`) | `hi-IN`, `mr-IN`, `en-IN` in Chrome/Edge; Safari support varies | Browser-vendor service: Chrome sends audio to Google's speech service; Edge to Microsoft's; Safari to Apple's. **Not on-device in Chrome.** | Works in Expo **web** build only | Free | **Implemented** behind an abstraction; web use needs company policy approval for vendor processing |
| `expo-speech-recognition` (community, jamsch) | Locale support depends on OS recognizer + downloaded language packs; Hindi generally available on Android, Marathi offline support is inconsistent across devices | Wraps Android `SpeechRecognizer` / iOS `SFSpeechRecognizer` / Web Speech. `requiresOnDeviceRecognition` defaults **false** (audio may go to Google/Apple); on-device needs iOS 17+ / Android 13+ with downloaded language model | **No — native code, needs a development build** + config plugin + mic/speech permissions | Free (OS recognizer) | Recommended native path, **not installed**: adding it changes the build pipeline (dev client / EAS), which is a company decision |
| `@react-native-voice/voice` | Android hi worked historically; iOS Indian-language support poor | OS recognizer | No (native) | Free | **Rejected**: deprecated/archived; README points to `expo-speech-recognition` |
| On-device Whisper (`whisper.rn`, `react-native-executorch`) | Multilingual models cover hi/mr; quality/size trade-off (small model ≈ 180 MB class) | Fully on-device, offline, private | No (native, large model asset) | Free software; app-size/device cost | Future option if offline Marathi accuracy is required and device fleet can carry the model |
| Cloud STT APIs (Google/Azure/AWS/Bhashini etc.) | Strong hi/mr | Audio uploaded to vendor | Via backend | **Paid / account required** | **Rejected** for now: no purchased services, no external audio upload without approved config |

Sources consulted 2026-12-26: expo-speech-recognition project
documentation/reviews (native module, development build required,
`requiresOnDeviceRecognition` semantics, Android 13+/iOS 17 on-device
constraints), react-native-voice deprecation notice, Web Speech API
browser-support references (Chrome/Edge/Safari; Firefox unsupported;
Chrome processes audio via Google's online service; `hi-IN`/`mr-IN`
locale codes).

## 3. What is implemented

- `mobile/src/voice/recognizer.ts` — `SpeechRecognizer` interface;
  Web Speech implementation (en-IN/hi-IN/mr-IN, interim + final
  results, permission/unavailable/recognition error mapping);
  `UnavailableRecognizer` graceful fallback everywhere else.
  **No audio is recorded, stored or uploaded by app code** — only
  transcript text leaves the recognizer.
- `mobile/src/voice/transcript.ts` — pure state machine:
  idle → listening → review (editable) → saved/queued; retry appends;
  recognition failure falls back to manual entry with text preserved;
  speaking-language switch never discards text.
- `mobile/src/components/VoiceRemarkPanel.tsx` — shown at every NG
  checkpoint (checkpoint detail; mic button on NG rows in the
  checklist opens it). Language chips en/hi/mr, start/stop, interim
  text, editable transcript, review notice, save. Manual typing is
  always available in the same panel and in the existing Remarks field.
- Save path: transcript is written into the draft checkpoint remark
  immediately (NG-remark gate satisfied offline), then
  `POST /api/v1/inspections/{id}/voice-remarks`; offline / no server
  inspection yet → queued in `mobile/src/voice/queue.ts`
  (AsyncStorage, dedupe + idempotent `client_mutation_id`, FIFO drain
  on sync, never silently dropped). This queue is deliberately
  separate from the submit outbox so a voice remark can never block
  or be confused with a queued submit.
- Backend `voice_remarks` table + endpoints (create/list/patch):
  owner-only create/edit while DRAFT, reviewer/dashboard read,
  other inspectors get 404, checkpoint must belong to the inspection,
  submitted inspections immutable (409), transcript stored **verbatim**
  (validated non-blank only), audit-logged, `audio_stored=false`
  always. Audio fields in the request are rejected (422).

## 4. Limitations / blocked items (honest classification)

- **Native Android/iOS speech recognition does not work in Expo Go**
  and is not bundled. On native builds today the mic panel shows
  "not available on this device/build" and the inspector types the
  remark (manual fallback + queue + backend all work). Enabling
  native recognition requires the company to approve:
  1. installing `expo-speech-recognition` + its config plugin
     (microphone + speech-recognition permission strings in app.json),
  2. shipping a development/production build instead of Expo Go,
  3. deciding on-device-only (`requiresOnDeviceRecognition`) vs OS
     cloud recognizer, per language — Marathi on-device availability
     must be verified on the actual device fleet,
  4. implementing `NativeSpeechRecognizer` behind the existing
     interface (small, contained change).
- **Web build**: Chrome/Edge send audio to the browser vendor's
  speech service. That is not an upload by this app, but production
  web use still needs explicit company policy approval; until then
  treat web voice as evaluation-only. Firefox has no Web Speech
  recognition — manual fallback applies.
- Recognition accuracy for shop-floor noise, accents and Marathi
  dialect is **unverified** — needs a device trial with inspectors.
  The review-and-correct step is therefore mandatory in the UI flow,
  not optional.

## 5. Audio storage policy

- Default: **transcript only**. `voice_remarks.audio_stored=false`,
  `audio_object_key=NULL`; there is no audio upload endpoint.
- Company flag: application setting `voice.audio_storage_enabled`
  (absent/false = transcript-only; surfaced by
  `GET /api/v1/i18n/languages`). Enabling the flag alone does not
  store audio — an approved capture/upload/retention path must be
  designed first (consent, retention vs the ~7-year record target,
  access control, deletion). Do not enable without that design.
