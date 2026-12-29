import * as fs from 'fs';
import * as path from 'path';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8');
const scanner = read('src/components/scanner.tsx');
const scan = read('app/(tabs)/scan.tsx');
const camera = read('app/camera.tsx');
const photoCompress = read('src/lib/photoCompress.ts');

describe('scan/camera perf — camera released on blur, stable props', () => {
  it('scanner unmounts CameraView on blur/pause and resets torch', () => {
    expect(scanner).toContain('useFocusEffect');
    expect(scanner).toContain('setFocused(false); setTorch(false);');
    expect(scanner).toContain('perm?.granted && focused && active');
    expect(scanner).toContain("t('scanner.cameraPaused')"); // 'Camera paused' // same-height placeholder, no layout shift
  });

  it('scanner CameraView props are module-stable; component memoised', () => {
    expect(scanner).toContain('const BARCODE_SETTINGS:');
    expect(scanner).toContain('barcodeScannerSettings={BARCODE_SETTINGS}');
    expect(scanner).toContain('onBarcodeScanned={onBarcodeScanned}');
    expect(scanner).toContain('export const Scanner = React.memo(');
    expect(scanner).toContain('clearTimeout(lockTimer.current)');
  });

  it('scan screen: stable callbacks, busy guard, paused behind sheet', () => {
    expect(scan).toContain('const onCode = useCallback(');
    expect(scan).toContain('if (busyRef.current) return;');
    expect(scan).toContain('active={!machine}');
    expect(scan).toContain('const pickFallback = useMemo(');
  });

  it('camera screen unmounts preview on blur, grid tiles memoised', () => {
    expect(camera).toContain('useFocusEffect');
    expect(camera).toContain('{focused ? <CameraView');
    expect(camera).toContain('const PhotoTile = React.memo(');
  });

  it('compress keeps 1600px-max JPEG rule but never upscales', () => {
    expect(photoCompress).toContain('EVIDENCE_MAX_WIDTH = 1600');
    expect(photoCompress).toContain('EVIDENCE_JPEG_QUALITY = 0.72');
    expect(photoCompress).toContain('sourceWidth <= EVIDENCE_MAX_WIDTH');
    expect(camera).toContain('compressEvidencePhoto as compress');
    expect(camera).toContain('captureWidthRef.current = pic.width');
    expect(camera).toContain('captureWidthRef.current = r.assets[0].width');
  });
});
