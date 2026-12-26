/** Barcode label photos required by the backend submit gate (READY photos of
 * photo_type BARCODE_INTERNAL / BARCODE_EXTERNAL / BARCODE_BIN_CARD). */
import { BARCODE_STEPS } from './barcodes';

export interface BarcodePhotoStep {
  barcodeType: string; title: string; photoType: string;
  present: boolean; uploaded: boolean; uri?: string;
}

export const BARCODE_PHOTO_TYPES = BARCODE_STEPS.map((s) => `BARCODE_${s.type}`);

export function barcodePhotoStatus(
  photoUris: { uri: string; photo_type: string; serverPhotoId?: string }[] | undefined | null,
): BarcodePhotoStep[] {
  const photos = photoUris ?? [];
  return BARCODE_STEPS.map((s) => {
    const photoType = `BARCODE_${s.type}`;
    const matches = photos.filter((p) => p.photo_type === photoType);
    const uploaded = matches.find((p) => p.serverPhotoId);
    const latest = uploaded ?? matches[matches.length - 1];
    return {
      barcodeType: s.type, title: s.title, photoType,
      present: matches.length > 0, uploaded: !!uploaded, uri: latest?.uri,
    };
  });
}

export const missingBarcodePhotos = (photoUris: Parameters<typeof barcodePhotoStatus>[0]) =>
  barcodePhotoStatus(photoUris).filter((s) => !s.present);

/** All 3 captured (local or uploaded) — the step can be left. */
export const allBarcodePhotosPresent = (photoUris: Parameters<typeof barcodePhotoStatus>[0]) =>
  barcodePhotoStatus(photoUris).every((s) => s.present);

/** All 3 uploaded (server READY) — what the submit gate actually requires. */
export const allBarcodePhotosUploaded = (photoUris: Parameters<typeof barcodePhotoStatus>[0]) =>
  barcodePhotoStatus(photoUris).every((s) => s.uploaded);
