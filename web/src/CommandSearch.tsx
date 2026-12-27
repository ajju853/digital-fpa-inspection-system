import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api, qs } from './api';
import { navGroupsFor } from './permissions';
import { Icon } from './ui';
import type { CursorPage, Inspection, Machine, Page, User } from './types';

/* Command search (⌘K / Ctrl+K): permission-filtered page navigation plus
   live inspection + machine lookup through the existing API helpers.
   Results only ever come from the backend — no placeholder rows. */

interface CmdItem {
  key: string;
  section: 'Pages' | 'Inspections' | 'Machines';
  icon: string;
  title: string;
  sub: string;
  to: string;
}

const humanStatus = (s: string) =>
  s.replace(/_/g, ' ').toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());

export default function CommandSearch({ user }: { user: User }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [debounced, setDebounced] = useState('');
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setOpen((o) => !o);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    if (open) {
      setQuery(''); setDebounced(''); setActive(0);
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [open ]);

  useEffect(() => {
    const t = setTimeout(() => setDebounced(query.trim()), 250);
    return () => clearTimeout(t);
  }, [query]);

  const groups = useMemo(() => navGroupsFor(user), [user]);
  const canInspections = groups.some((g) => g.items.some((n) => n.to === '/inspections'));
  const canMachines = groups.some((g) => g.items.some((n) => n.to === '/machines'));
  const searching = open && debounced.length >= 2;

  const inspQ = useQuery({
    queryKey: ['cmdk-inspections', debounced],
    queryFn: () => api<CursorPage<Inspection>>(`/inspections${qs({ search: debounced, limit: 6 })}`),
    enabled: searching && canInspections,
    staleTime: 15_000,
  });
  const machQ = useQuery({
    queryKey: ['cmdk-machines'],
    queryFn: () => api<Page<Machine>>(`/machines${qs({ page_size: 200 })}`),
    enabled: searching && canMachines,
    staleTime: 60_000,
  });

  const items = useMemo<CmdItem[]>(() => {
    const q = query.trim().toLowerCase();
    const pages: CmdItem[] = groups.flatMap((g) =>
      g.items
        .filter((n) => !q || n.label.toLowerCase().includes(q) || g.label.toLowerCase().includes(q))
        .map((n) => ({
          key: `page:${n.to}`, section: 'Pages' as const, icon: n.icon,
          title: n.label, sub: g.label, to: n.to,
        })));
    if (!searching) return pages.slice(0, 9);

    const inspections: CmdItem[] = (inspQ.data?.data ?? []).map((r) => ({
      key: `insp:${r.id}`, section: 'Inspections' as const, icon: 'clipboard',
      title: r.inspection_number ?? r.id.slice(0, 8),
      sub: [r.machine?.code, r.part?.part_number, humanStatus(r.status)].filter(Boolean).join(' · '),
      to: `/inspections/${r.id}`,
    }));
    const needle = debounced.toLowerCase();
    const machines: CmdItem[] = (machQ.data?.data ?? [])
      .filter((m) => m.code.toLowerCase().includes(needle)
        || m.name.toLowerCase().includes(needle)
        || (m.area?.name ?? '').toLowerCase().includes(needle))
      .slice(0, 6)
      .map((m) => ({
        key: `mach:${m.id}`, section: 'Machines' as const, icon: 'factory',
        title: m.code,
        sub: [m.name, m.area?.name, m.is_active ? 'Active' : 'Inactive'].filter(Boolean).join(' · '),
        to: '/machines',
      }));
    return [...inspections, ...machines, ...pages.slice(0, 5)];
  }, [groups, query, searching, inspQ.data, machQ.data, debounced]);

  useEffect(() => { setActive(0); }, [items.length, debounced]);

  const go = (item: CmdItem | undefined) => {
    if (!item) return;
    setOpen(false);
    navigate(item.to);
  };

  const onInputKey = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') { e.preventDefault(); setOpen(false); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setActive((a) => Math.min(a + 1, items.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); go(items[active]); }
  };

  useEffect(() => {
    listRef.current?.querySelector('[data-active="true"]')?.scrollIntoView({ block: 'nearest' });
  }, [active]);

  const loading = searching && (inspQ.isFetching || machQ.isFetching);
  const failed = searching && (inspQ.isError || machQ.isError);
  let lastSection = '';

  return (
    <>
      <button type="button" className="cmdk-trigger" onClick={() => setOpen(true)}
        aria-label="Search inspections, machines and pages" aria-keyshortcuts="Meta+K Control+K">
        <Icon name="search" size={16} />
        <span className="cmdk-trigger-text">Search inspections, machines, pages…</span>
        <kbd className="cmdk-kbd">{isMac ? '⌘K' : 'Ctrl K'}</kbd>
      </button>

      {open && (
        <div className="cmdk-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) setOpen(false); }}>
          <div className="cmdk" role="dialog" aria-modal="true" aria-label="Command search">
            <div className="cmdk-input-row">
              <Icon name="search" size={18} />
              <input ref={inputRef} className="cmdk-input" value={query}
                onChange={(e) => setQuery(e.target.value)} onKeyDown={onInputKey}
                placeholder="Search inspections, machines, pages…" aria-label="Command search"
                role="combobox" aria-expanded="true" aria-controls="cmdk-list"
                aria-activedescendant={items[active] ? `cmdk-${items[active].key}` : undefined} />
              {loading && <span className="spinner" aria-label="Searching" />}
              <kbd className="cmdk-kbd">Esc</kbd>
            </div>
            <div className="cmdk-list" id="cmdk-list" role="listbox" ref={listRef}>
              {items.map((item, i) => {
                const head = item.section !== lastSection ? item.section : null;
                lastSection = item.section;
                return (
                  <div key={item.key}>
                    {head && <div className="cmdk-section">{head}</div>}
                    <button type="button" id={`cmdk-${item.key}`} role="option"
                      aria-selected={i === active} data-active={i === active}
                      className={`cmdk-item ${i === active ? 'active' : ''}`}
                      onMouseEnter={() => setActive(i)} onClick={() => go(item)}>
                      <span className="cmdk-item-icon"><Icon name={item.icon} size={16} /></span>
                      <span className="cmdk-item-text"><b>{item.title}</b><span>{item.sub}</span></span>
                      <Icon name="chevR" size={15} />
                    </button>
                  </div>
                );
              })}
              {items.length === 0 && !loading && (
                <div className="cmdk-empty">
                  {failed
                    ? 'Search could not reach the server. Check your connection and try again.'
                    : debounced.length >= 2
                      ? `No inspections, machines or pages match “${debounced}”.`
                      : 'Type at least 2 characters to search inspections and machines.'}
                </div>
              )}
              {failed && items.length > 0 && (
                <div className="cmdk-empty">Some results could not be loaded — showing what is available.</div>
              )}
            </div>
            <div className="cmdk-foot">
              <span><kbd className="cmdk-kbd">↑↓</kbd> Navigate</span>
              <span><kbd className="cmdk-kbd">Enter</kbd> Open</span>
              <span><kbd className="cmdk-kbd">Esc</kbd> Close</span>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
