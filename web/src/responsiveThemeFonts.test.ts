import { describe, expect, it } from 'vitest';
import cssSrc from './styles.css?raw';
import fontsCss from './fonts.css?raw';
import indexHtml from '../index.html?raw';

// Scope 6+7 web guards: 1440/768/390 responsive layers, Daylight
// lime-on-white ban, offline bundled fonts with Devanagari fallback.
describe('web responsive + theme + fonts', () => {
  it('breakpoints cover desktop 1440, tablet 768 and phone 390', () => {
    expect(cssSrc).toContain('@media(max-width:1024px)'); // drawer/tablet
    expect(cssSrc).toContain('@media(max-width:640px)'); // phone
    expect(cssSrc).toContain('@media(max-width:560px)');
    expect(indexHtml).toContain('width=device-width, initial-scale=1.0');
    // A 340px min-width select must shrink inside a 390px phone card.
    expect(cssSrc).toContain('.select-wide{min-width:min(340px,100%)');
  });
  it('daylight never renders lime text on light surfaces', () => {
    expect(cssSrc).toContain(':root[data-theme="daylight"] .shell .setting-key{color:#3F6212}');
    expect(cssSrc).toContain(':root[data-theme="daylight"] .shell a{color:var(--ink)');
    expect(cssSrc).toContain(':root[data-theme="daylight"] .shell .btn-primary{background:var(--lime);color:#0B0C0B');
  });
  it('bundled Devanagari sits directly behind Inter/JetBrains (offline hi/mr)', () => {
    expect(cssSrc).toContain("--font-body:'Inter','Noto Sans Devanagari',system-ui");
    expect(cssSrc).toContain("--font-display:'Inter','Noto Sans Devanagari',system-ui");
    expect(cssSrc).toContain("--font-mono:'JetBrains Mono','Noto Sans Devanagari',ui-monospace");
    expect(fontsCss).toContain("url('/fonts/noto-sans-devanagari-devanagari-400-normal.woff2')");
    expect(fontsCss).toContain('unicode-range:U+0900-097F');
    expect(fontsCss).not.toMatch(/https?:|googleapis|gstatic/);
    expect(indexHtml).not.toMatch(/fonts\.googleapis|fonts\.gstatic/);
  });
});
