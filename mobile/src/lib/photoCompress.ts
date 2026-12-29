/** Shared evidence-photo compression: 1600px-max JPEG @ 0.72.
 *
 * One rule for every photo that leaves the device as evidence
 * (inspection camera, NCR/CAPA proof, changeover proof, IQC
 * packaging/COA/defect). Before this helper only the inspection
 * camera compressed; the other flows uploaded the picker's
 * full-resolution original (quality 0.85–0.9, often 3000px+),
 * costing upload time on plant Wi-Fi, offline-queue/vault space
 * and server storage for no extra evidence value.
 *
 * Golden-compare deliberately does NOT use this: its capture is
 * saved/uploaded as the original, unmodified (labelled as such).
 *
 * Failure returns the original URI — a manipulator error must
 * never lose the only copy of a proof photo. */
import * as ImageManipulator from 'expo-image-manipulator';

export const EVIDENCE_MAX_WIDTH = 1600;
export const EVIDENCE_JPEG_QUALITY = 0.72;

export async function compressEvidencePhoto(
  uri: string, sourceWidth?: number,
): Promise<string> {
  try {
    // Resizing an already-smaller image UP to 1600 only inflates
    // the vault file and upload, so skip the resize pass then;
    // format/quality normalisation stays.
    const actions = sourceWidth && sourceWidth <= EVIDENCE_MAX_WIDTH
      ? [] : [{ resize: { width: EVIDENCE_MAX_WIDTH } }];
    const r = await ImageManipulator.manipulateAsync(uri, actions, {
      compress: EVIDENCE_JPEG_QUALITY,
      format: ImageManipulator.SaveFormat.JPEG,
    });
    return r.uri;
  } catch { return uri; }
}
