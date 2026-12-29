import * as fs from 'fs';
import * as path from 'path';

const read = (p: string) => fs.readFileSync(path.join(__dirname, '..', p), 'utf8');
const scanner = read('src/components/scanner.tsx');
const scan = read('app/(tabs)/scan.tsx');
const icons = read('src/components/icons.tsx');

describe('scan polish — reticle, torch, merged fallback', () => {
  it('viewfinder 308px, centred 186 reticle, sleek 3.5 brackets, caption in flow', () => {
    expect(scanner).toContain('height: 308');
    expect(scanner).toContain('width: 186, height: 186');
    expect(scanner).toContain("borderTopWidth: p[0] === 't' ? 3.5 : 0");
    expect(scanner).not.toContain('height: 340');
    expect(scanner).not.toContain('bottom: 14');
    expect(scanner).toContain("t('scanner.alignCode')"); // 'Align the code inside the frame'
    expect(scanner).toContain("backgroundColor: 'rgba(10,12,10,0.36)'");
  });

  it('camera-ready chip + torch toggle wired to enableTorch, zap glyph exists', () => {
    expect(scanner).toContain("t('scanner.cameraReady')"); // 'Camera ready'
    expect(scanner).toContain('enableTorch={torch}');
    expect(scanner).toContain('const [torch, setTorch] = useState(false)');
    expect(scanner).toContain('name="zap"');
    expect(icons).toContain('zap: [');
    // Lock debounce + barcode types preserved.
    expect(scanner).toContain('}, 1200);');
    expect(scanner).toContain("'qr', 'code128'");
  });

  it('one compact fallback card: Type code | Pick machine, manualFooter back-compat', () => {
    expect(scanner).toContain('onPickFallback');
    expect(scanner).toContain("t('scanner.cantScan')"); // "Can't scan?" 
    expect(scanner).toContain("t('scanner.worksOffline')"); // 'Works offline too'
    expect(scanner).toContain("t('scanner.typeCode')"); // 'Type code'
    expect(scanner).toContain('manualFooter');
    expect(scanner).toContain("t('scanner.instead', { label: onPickFallback.label })"); // '{label} instead ›'
    expect(scan).toContain("label: t('scan.pickMachine'), icon: 'machine' as const");
    expect(scan).toContain("router.push('/areas')");
    expect(scan).not.toContain('Pick machine manually');
    expect(scan).not.toContain("Can't scan? Pick the machine manually.");
  });

  it('compact scan header, empty hint omitted, guards preserved', () => {
    expect(scan).toContain("t('scan.subtitle')"); // 'Point at the machine QR label to start FPA'
    expect(scan).toContain('paddingBottom: 6');
    expect(scan).toContain('hint=""');
    expect(scanner).toContain('{hint ?');
    expect(scan).toContain('validateQrPayload');
    expect(scan).toContain("'/machines/qr/validate'");
    expect(scan).toContain('canInspect');
    expect(scan).toContain('tabBarInset');
  });
});
