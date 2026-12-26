export const BARCODE_STEPS = [
  { type: 'INTERNAL', title: 'Internal barcode', hint: 'Scan the internal part identification barcode.' },
  { type: 'EXTERNAL', title: 'External barcode', hint: 'Scan the external part identification barcode.' },
  { type: 'BIN_CARD', title: 'Bin card barcode', hint: 'Scan the material / bin card barcode.' },
] as const;
