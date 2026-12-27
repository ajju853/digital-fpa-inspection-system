/**
 * Cross-platform alert dialog.
 *
 * react-native-web's Alert.alert is a no-op, so on Expo Web every
 * confirmation/error dialog silently did nothing (Log out included).
 * Native iOS/Android keep the real Alert.alert untouched. On web every
 * dialog is an in-app DOM modal with one button per option — never
 * window.alert/window.confirm, which browsers silently block (returning
 * false) inside sandboxed iframes / embedded previews, making e.g.
 * Log out appear to do nothing. Dismissing the modal (backdrop /
 * Escape) is treated as Cancel — a destructive or discard action is
 * never chosen by default, so unsynced work is never silently discarded.
 */
import { Alert, Platform } from 'react-native';

export interface AlertButton {
  text?: string;
  style?: 'default' | 'cancel' | 'destructive';
  onPress?: () => void | Promise<void>;
}

function showWebModal(title: string, message: string | undefined, buttons: AlertButton[]): void {
  const doc = (globalThis as any).document;
  if (!doc?.createElement || !doc.body) {
    // No DOM (SSR/prerender): never guess a destructive choice.
    const cancel = buttons.find((b) => b.style === 'cancel');
    cancel?.onPress?.();
    return;
  }
  const overlay = doc.createElement('div');
  overlay.setAttribute('role', 'dialog');
  overlay.setAttribute('aria-modal', 'true');
  overlay.setAttribute('aria-label', title);
  Object.assign(overlay.style, {
    position: 'fixed', inset: '0', zIndex: '9999', display: 'flex',
    alignItems: 'center', justifyContent: 'center', padding: '20px',
    background: 'rgba(6, 8, 6, 0.72)', boxSizing: 'border-box',
    backdropFilter: 'blur(8px)', WebkitBackdropFilter: 'blur(8px)',
  });
  const card = doc.createElement('div');
  Object.assign(card.style, {
    background: '#1e201e', color: '#ffffff', borderRadius: '28px',
    border: '1px solid #2e332e',
    padding: '22px', maxWidth: '420px', width: '100%', boxSizing: 'border-box',
    boxShadow: '0 18px 50px rgba(0,0,0,0.55)', fontFamily: 'system-ui, sans-serif',
  });
  const heading = doc.createElement('div');
  heading.textContent = title;
  Object.assign(heading.style, { fontSize: '19px', fontWeight: '800', marginBottom: '8px' });
  card.appendChild(heading);
  if (message) {
    const body = doc.createElement('div');
    body.textContent = message;
    Object.assign(body.style, {
      fontSize: '15px', lineHeight: '1.45', color: '#b4bcb4',
      whiteSpace: 'pre-line', marginBottom: '18px',
    });
    card.appendChild(body);
  }
  let closed = false;
  const close = (button?: AlertButton) => {
    if (closed) return;
    closed = true;
    overlay.remove?.();
    doc.removeEventListener?.('keydown', onKey);
    button?.onPress?.();
  };
  const onKey = (e: any) => {
    if (e?.key === 'Escape') close(buttons.find((b) => b.style === 'cancel'));
  };
  doc.addEventListener?.('keydown', onKey);
  overlay.addEventListener('click', (e: any) => {
    if (e?.target === overlay) close(buttons.find((b) => b.style === 'cancel'));
  });
  for (const button of buttons) {
    const el = doc.createElement('button');
    el.type = 'button';
    el.textContent = button.text ?? 'OK';
    const destructive = button.style === 'destructive';
    const cancel = button.style === 'cancel';
    Object.assign(el.style, {
      display: 'block', width: '100%', minHeight: '52px', marginTop: '10px',
      borderRadius: '999px',
      border: destructive ? '1.5px solid #ff3b30' : cancel ? '1px solid #3a3f3a' : 'none',
      background: destructive || cancel ? 'transparent' : '#dcff00',
      color: destructive ? '#ff7a70' : cancel ? '#ffffff' : '#121412',
      fontSize: '16px', fontWeight: '700', cursor: 'pointer',
    });
    el.addEventListener('click', () => close(button));
    card.appendChild(el);
  }
  overlay.appendChild(card);
  doc.body.appendChild(overlay);
}

export function showAlert(title: string, message?: string, buttons?: AlertButton[]): void {
  if (Platform.OS !== 'web') {
    Alert.alert(title, message, buttons);
    return;
  }
  const list = buttons && buttons.length ? buttons : [{ text: 'OK' }];
  showWebModal(title, message, list);
}
