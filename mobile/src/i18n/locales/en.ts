/**
 * English (canonical) UI strings — source of truth for every key.
 * Checkpoint names/descriptions are NOT invented here: real checkpoint
 * wording is configured by Quality Engineering (template + backend
 * checkpoint translations). Until then checkpoints show the localized
 * placeholder below with their canonical code (CP-01..CP-20).
 * Adding a language: copy this file to locales/<code>.ts, translate,
 * register it in ../index.ts. Missing keys fall back to English.
 */
export const en = {
  // Language selector
  'language.title': 'Language',
  'language.en': 'English',
  'language.hi': 'हिन्दी (Hindi)',
  'language.mr': 'मराठी (Marathi)',
  'language.note': 'Language can be changed anytime, even during an inspection. Your progress and results do not change.',
  'language.reviewNote': 'Hindi/Marathi wording is illustrative until the Quality team reviews it.',

  // Common actions
  'common.save': 'Save',
  'common.cancel': 'Cancel',
  'common.continue': 'Continue',
  'common.back': 'Back',
  'common.next': 'Next',
  'common.previous': 'Previous',
  'common.done': 'Done',
  'common.retry': 'Retry',
  'common.required': 'REQUIRED',
  'common.optional': 'Optional',

  // OK / NG (tokens stay OK/NG in every language for safety; the
  // localized word is shown alongside, never instead of the token)
  'result.ok': 'OK',
  'result.ng': 'NG',
  'result.okWord': 'OK — pass',
  'result.ngWord': 'NG — defect',
  'result.markOk': 'Mark OK',
  'result.markNg': 'Mark NG',

  // Checklist
  'checklist.title': 'Checkpoints',
  'checklist.done': '{done}/{total} done',
  'checklist.instruction': 'Tap OK or NG for each checkpoint. Tap a row for remarks & photo.',
  'checklist.ngMarked': '{count} NG marked — add remarks/photos in checkpoint detail',
  'checklist.detailRemarkPhoto': 'Detail · remark · photo',
  'checklist.saveContinue': 'Save & continue',
  'checklist.noActive': 'No active inspection',
  'checklist.goHome': 'Go home',
  'checklist.emptyTitle': 'No enabled checkpoints',
  'checklist.emptyHint': 'Checkpoints are configured by Quality Engineering. Disabled placeholders are hidden.',
  'checklist.pendingTitle': 'Checkpoints pending',
  'checklist.pendingBody': '{count} required checkpoint(s) not marked yet.',
  'checklist.ngRemarkTitle': 'NG remark required',
  'checklist.ngRemarkBody': '{count} NG checkpoint(s) need a remark before continuing. Open Detail · remark · photo for: {codes}',
  'checklist.notOnServerTitle': 'Not created on server',
  'checklist.notOnServerBody': 'Create the inspection online first (Part information step).',
  'checklist.offlineTitle': 'Offline — saved locally',
  'checklist.offlineBody': 'Results saved in draft; not approved until server confirms.',
  'checklist.saveFailed': 'Save failed',
  'checklist.nextPending': 'Next pending',
  'checklist.allMarked': 'All marked',
  'checklist.ngRemarkInline': 'Remark (required for NG)',
  'checklist.ngRemarkMissing': 'Remark required for NG',
  'checklist.addPhoto': 'Add photo',
  'checklist.detail': 'Detail',

  // Checkpoint detail
  'checkpoint.requiredBadge': 'REQUIRED CHECKPOINT',
  'checkpoint.notFound': 'Checkpoint not found',
  'checkpoint.backToChecklist': 'Back to checklist',
  'checkpoint.gradeReference': 'SURFACE GRADE REFERENCE',
  'checkpoint.gradeGallery': 'Open grade reference gallery',
  'checkpoint.gradeNotConfigured': 'Not configured',
  'checkpoint.selected': 'SELECTED',
  'checkpoint.remarks': 'Remarks',
  'checkpoint.remarkNgPlaceholder': 'Describe the defect (required for NG)…',
  'checkpoint.remarkPlaceholder': 'Optional remark…',
  'checkpoint.remarkRequiredError': 'Remark is required for NG — submit will be blocked without it.',
  'checkpoint.measuredValue': 'Measured value (if applicable)',
  'checkpoint.capturePhoto': 'Capture photo ({count} attached)',
  // Placeholder checkpoint naming until Quality configures real names.
  'checkpoint.placeholderLabel': 'Checkpoint {code} [Quality to configure]',
  'checkpoint.placeholderInstruction': 'Checkpoint name and instruction are configured by Quality Engineering. Mark OK or NG as per your training.',

  // Camera
  'camera.title': 'Capture photo',
  'camera.permissionNeeded': 'Camera permission needed',
  'camera.allow': 'Allow camera',
  'camera.usePickerWeb': 'Use photo picker on web',
  'camera.capture': 'Capture photo',
  'camera.processing': 'Processing…',
  'camera.pickGallery': 'Pick from gallery',
  'camera.attached': 'Attached ({count})',
  'camera.none': 'No photos yet. Capture at least one evidence photo.',
  'camera.uploaded': 'Uploaded',
  'camera.localOnly': 'Local only',
  'camera.continueSummary': 'Continue to summary',
  'camera.savedLocally': 'Saved locally',
  'camera.savedLocallyBody': 'Photo kept in draft; upload when back online.',
  'camera.uploadPending': 'Upload pending',
  'camera.instruction': 'Frame the defect clearly, avoid glare, and keep the part filling the photo.',
  'camera.vaultBadge': 'AES-256',
  'camera.vaultNote': 'Encrypted on device · uploads when online',
  'camera.goldenOverlay': 'Golden overlay',
  'camera.loadingPhoto': 'Opening…',
  'camera.photoUnavailable': 'Photo unavailable',
  'camera.addMore': 'Add more',
  'camera.livePreview': 'Live preview',
  'camera.livePreviewMeta': '1600px JPEG · secure vault',
  'camera.encryptedVault': 'ENCRYPTED VAULT',
  'camera.backBarcode': 'Back to barcode photos',
  'camera.notReady': 'Camera is not ready yet — wait a moment and try again.',
  'camera.secureFailed': 'Photo could not be secured on this device',
  'camera.secureFailedBody': '{error} Please retake the photo.',

  // Status labels (canonical status codes never change; only display)
  'status.DRAFT': 'Draft',
  'status.PENDING': 'Pending',
  'status.SUBMITTED': 'Submitted',
  'status.APPROVED': 'Approved',
  'status.REJECTED': 'Rejected',
  'status.UNDER_REVIEW': 'Under review',
  'status.CLOSED': 'Closed',
  'status.PENDING_SYNC': 'Pending sync — not approved',

  // Validation / warnings
  'validation.required': 'This field is required.',
  'validation.ngRemarkRequired': 'A remark is required for every NG checkpoint.',
  'validation.offlineQueued': 'Saved on this device. It will sync when you are back online — not approved until the server confirms.',

  // Voice remarks
  'voice.title': 'Voice remark',
  'voice.add': 'Add voice remark',
  'voice.record': 'Record voice remark',
  'voice.start': 'Start speaking',
  'voice.stop': 'Stop',
  'voice.listening': 'Listening… speak now',
  'voice.review': 'Review and correct the text before saving. It is saved exactly as shown — never translated.',
  'voice.transcriptLabel': 'Remark text (editable)',
  'voice.saveRemark': 'Save remark',
  'voice.saved': 'Remark saved.',
  'voice.queuedOffline': 'Remark saved on device and queued for sync.',
  'voice.manualAlways': 'You can always type the remark manually instead.',
  'voice.unavailable': 'Speech recognition is not available on this device/build. Please type the remark.',
  'voice.permissionDenied': 'Microphone permission denied. Please type the remark or allow microphone access.',
  'voice.error': 'Speech recognition failed. Please retry or type the remark.',
  'voice.retry': 'Retry voice',
  'voice.language': 'Speaking language',
  'voice.privacy': 'Only the reviewed text is saved. No audio is stored or uploaded by this app.',
  'voice.privacyWeb': 'Only the reviewed text is saved by this app. On web, your browser vendor (e.g. Chrome) may process audio online to create the transcript.',
} as const;

export type TranslationKey = keyof typeof en;
export type LocaleStrings = Partial<Record<TranslationKey, string>>;
