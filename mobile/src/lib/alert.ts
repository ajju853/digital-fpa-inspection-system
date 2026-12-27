/**
 * Cross-platform alert dialog.
 *
 * react-native-web's Alert.alert is a no-op, so on Expo Web every
 * confirmation/error dialog silently did nothing (Log out included).
 * Native iOS/Android keep the real Alert.alert untouched. On web:
 *  - 0/1 button (no cancel choice): window.alert, then that button's
 *    onPress runs.
 *  - Cancel + one action: window.confirm — OK runs the action,
 *    Cancel runs the cancel button's onPress (if any) and nothing else.
 *  - Anything else (e.g. Cancel / Sync now / Discard & log out): an
 *    in-app DOM modal with one button per option. Dismissing it
 *    (backdrop / Escape) is treated as Cancel — a destructive or
 *    discard action is never chosen by default, so unsynced work is
 *    never silently discarded.
 */
import { Alert, Platform } from 'react-native';

export interface AlertButton {
  text?: string;
  style?: 'default' | 'cancel' | 'destructive';
  onPress?: () => void | Promise<void>;
}

function dialogText(title: string, message?: string): string {
  return message ? `${title}\n\n${message}` : title;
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
    background: 'rgba(10, 18, 32, 0.55)', boxSizing: 'border-box',
  });
  const card = doc.createElement('div');
  Object.assign(card.style, {
    background: '#ffffff', color: '#0f1c2e', borderRadius: '16px',
    padding: '22px', maxWidth: '420px', width: '100%', boxSizing: 'border-box',
    boxShadow: '0 18px 50px rgba(0,0,0,0.28)', fontFamily: 'system-ui, sans-serif',
  });
  const heading = doc.createElement('div');
  heading.textContent = title;
  Object.assign(heading.style, { fontSize: '19px', fontWeight: '800', marginBottom: '8px' });
  card.appendChild(heading);
  if (message) {
    const body = doc.createElement('div');
    body.textContent = message;
    Object.assign(body.style, {
      fontSize: '15px', lineHeight: '1.45', color: '#42536a',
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
      display: 'block', width: '100%', minHeight: '48px', marginTop: '10px',
      borderRadius: '12px', border: cancel ? '1px solid #cbd6e4' : 'none',
      background: destructive ? '#c62828' : cancel ? '#ffffff' : '#0b5ed7',
      color: cancel ? '#0f1c2e' : '#ffffff',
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
  const win = (globalThis as any).window;
  if (!win?.alert) {
    // Web prerender/SSR without a window: fall back, never crash.
    Alert.alert(title, message, buttons);
    return;
  }
  const list = buttons ?? [];
  const cancel = list.find((b) => b.style === 'cancel');
  const actions = list.filter((b) => b.style !== 'cancel');

  if (list.length <= 1) {
    win.alert(dialogText(title, message));
    list[0]?.onPress?.();
    return;
  }
  if (cancel && actions.length === 1) {
    const action = actions[0];
    const ok = win.confirm(
      `${dialogText(title, message)}\n\nOK = ${action.text ?? 'OK'} · Cancel = ${cancel.text ?? 'Cancel'}`,
    );
    (ok ? action : cancel).onPress?.();
    return;
  }
  showWebModal(title, message, list);
}
