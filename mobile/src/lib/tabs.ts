/** Bottom-tab configuration (Ajju, 2026-12-26): Home, History, Scan
 * (raised centre), Notifications, Profile. Drafts live inside History; the
 * Pending/Review route stays reachable from Home but is not a tab. */
export interface TabDef {
  name: string;
  title: string;
  icon: string;
  centre?: boolean;
}

export const BOTTOM_TABS: TabDef[] = [
  { name: 'index', title: 'Home', icon: 'home' },
  { name: 'history', title: 'History', icon: 'history' },
  { name: 'scan', title: 'Scan', icon: 'qr', centre: true },
  { name: 'notifications', title: 'Alerts', icon: 'alerts' }, // short label: 'Notifications' truncates in the 5-tab pill at 320-390pt
  { name: 'profile', title: 'Profile', icon: 'profile' },
];

/** Routes that exist under (tabs) but must not appear in the tab bar. */
export const HIDDEN_TAB_ROUTES = ['pending'];
