import { useState, type FormEvent } from 'react';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, qs } from '../api';
import { useAuth } from '../auth';
import { ROLE_LABELS, canManageUsers } from '../permissions';
import { EmptyState, ErrorState, Icon, Modal, PageHead, PasswordField, SkeletonRows, errText, initials, useDebouncedValue, useToast } from '../ui';
import type { Page, Role, User } from '../types';

export default function Users() {
  const { user: me } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const manage = canManageUsers(me); // Admin only; QM view
  const [creating, setCreating] = useState(false);
  const [rolesFor, setRolesFor] = useState<User | null>(null);
  const [pickedRoles, setPickedRoles] = useState<string[]>([]);
  const [form, setForm] = useState({ username: '', full_name: '', password: '', email: '', employee_id: '', roles: ['INSPECTOR'] });
  const [search, setSearch] = useState('');

  // Server-side search (username/full name) so users beyond the first
  // page are findable; key includes the term so it never poisons the
  // plain ['users'] cache the Audit page falls back to.
  const debouncedSearch = useDebouncedValue(search.trim());
  const users = useQuery({
    queryKey: ['users', debouncedSearch],
    queryFn: () => api<Page<User>>(`/users${qs({ page_size: 200, q: debouncedSearch || undefined })}`),
    placeholderData: keepPreviousData, // no skeleton flash per keystroke
  });
  const roles = useQuery({ queryKey: ['roles'], queryFn: () => api<Role[]>('/roles') });
  const invalidate = () => qc.invalidateQueries({ queryKey: ['users'] });

  const create = useMutation({
    mutationFn: () => api('/users', {
      method: 'POST',
      body: { username: form.username.trim(), full_name: form.full_name.trim(), password: form.password, email: form.email.trim() || null, employee_id: form.employee_id.trim() || null, roles: form.roles },
    }),
    onSuccess: () => {
      toast('success', `User ${form.username.trim()} created`); setCreating(false);
      setForm({ username: '', full_name: '', password: '', email: '', employee_id: '', roles: ['INSPECTOR'] });
      invalidate();
    },
    onError: (e) => toast('error', errText(e)),
  });
  const setRoles = useMutation({
    mutationFn: () => api(`/users/${rolesFor!.id}/roles`, { method: 'POST', body: { roles: pickedRoles } }),
    onSuccess: () => { toast('success', 'Roles updated'); setRolesFor(null); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const deactivate = useMutation({
    mutationFn: (u: User) => api(`/users/${u.id}/deactivate`, { method: 'POST', body: {} }),
    onSuccess: (_d, u) => { toast('success', `${u.username} deactivated`); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });
  const reactivate = useMutation({
    mutationFn: (u: User) => api(`/users/${u.id}`, { method: 'PATCH', body: { is_active: true } }),
    onSuccess: (_d, u) => { toast('success', `${u.username} reactivated`); invalidate(); },
    onError: (e) => toast('error', errText(e)),
  });

  function toggleRole(list: string[], code: string) {
    return list.includes(code) ? list.filter((r) => r !== code) : [...list, code];
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    if (form.username.trim().length < 3 || !form.full_name.trim() || form.password.length < 12) {
      toast('error', 'Username (min 3), full name and password (min 12) are required.'); return;
    }
    if (form.roles.length === 0) { toast('error', 'Pick at least one role.'); return; }
    create.mutate();
  }
  const rolePicker = (value: string[], onChange: (v: string[]) => void) => (
    roles.isLoading
      ? <span className="hint">Loading roles…</span>
      : roles.isError
        ? <span className="err">Roles could not be loaded — close and retry.</span>
        : (
          <div className="chip-row" role="group" aria-label="Roles">
            {(roles.data ?? []).map((r) => (
              <button key={r.code} type="button" aria-pressed={value.includes(r.code)} className={`chip ${value.includes(r.code) ? 'active' : ''}`}
                onClick={() => onChange(toggleRole(value, r.code))}>{r.name}</button>
            ))}
          </div>
        )
  );

  return (
    <>
      <style>{'@media (max-width:560px){.form-grid{grid-template-columns:1fr}.toolbar .search-box{max-width:none!important;margin-left:0!important;flex:1 1 100%}}'}</style>
      <PageHead title="Users" sub={manage ? 'Create accounts, assign roles, deactivate access' : 'Read-only view for Quality Manager'}
        actions={manage ? <button type="button" className="btn btn-primary"
          onClick={() => { setForm({ username: '', full_name: '', password: '', email: '', employee_id: '', roles: ['INSPECTOR'] }); setCreating(true); }}>
          <Icon name="plus" size={15} /> Create User</button> : undefined} />

      <div className="toolbar">
        <div className="search-box grow" style={{ maxWidth: 360 }}>
          <Icon name="search" size={16} />
          <input className="input" placeholder="Search by name or username…" value={search}
            onChange={(e) => setSearch(e.target.value)} aria-label="Search users" />
        </div>
        {search.trim() && (
          <button type="button" className="btn btn-sm" onClick={() => setSearch('')}>
            <Icon name="x" size={14} /> Clear
          </button>
        )}
      </div>
      {roles.isError && (
        <div className="banner banner-warn" role="alert"><Icon name="alertTriangle" size={18} />
          <div><b>Roles could not be loaded</b>{errText(roles.error)}</div>
          <button type="button" className="btn btn-sm" style={{ marginLeft: 'auto' }} onClick={() => roles.refetch()}>Retry</button>
        </div>
      )}
      {(users.data?.total ?? 0) > (users.data?.data.length ?? 0) && (
        <div className="banner banner-warn"><Icon name="alertTriangle" size={18} />
          <div><b>Showing first {users.data?.data.length} of {users.data?.total} users</b>Search to narrow the list.</div>
        </div>
      )}
      {users.isLoading ? <SkeletonRows rows={6} />
        : users.isError ? <ErrorState error={users.error} onRetry={() => users.refetch()} />
        : (users.data?.data ?? []).length === 0
          ? <EmptyState icon="users" title={search.trim() ? 'No users match your search' : 'No users'}
              hint={search.trim() ? 'Try a different name or username.' : 'Seeded demo users appear here after backend startup.'} />
          : (
            <div className="table-wrap"><table style={{ minWidth: 940 }}>
              <thead><tr><th>User</th><th>Employee ID</th><th>Roles</th><th>Status</th>{manage && <th style={{ textAlign: 'right' }}>Actions</th>}</tr></thead>
              <tbody>
                {(users.data?.data ?? []).map((u) => (
                  <tr key={u.id} style={u.is_active ? undefined : { opacity: 0.55 }}>
                    <td>
                      <div style={{ display: 'flex', gap: 11, alignItems: 'center' }}>
                        <span className="avatar" aria-hidden="true">{initials(u.full_name)}</span>
                        <span><div className="td-main">{u.full_name}{u.id === me?.id && <span className="tag" style={{ marginLeft: 8 }}>you</span>}</div>
                        <div className="td-sub">@{u.username}{u.email ? ` · ${u.email}` : ''}{u.must_change_password ? ' · must change password' : ''}</div></span>
                      </div>
                    </td>
                    <td className="mono">{u.employee_id ?? '—'}</td>
                    <td>{u.roles.map((r) => <span key={r} className="tag" style={{ margin: '0 6px 4px 0' }}>{ROLE_LABELS[r] ?? r}</span>)}</td>
                    <td><span className={`pill ${u.is_active ? 'pill-ok' : 'pill-ng'}`}><><i className="pill-dot" />{u.is_active ? 'Active' : 'Deactivated'}</></span></td>
                    {manage && <td><div className="row-actions">
                      {/* Backend separation of duties: own roles cannot be
                          changed (409) — disable instead of offering it. */}
                      <button type="button" className="btn btn-sm" disabled={u.id === me?.id}
                        title={u.id === me?.id ? 'You cannot change your own roles' : undefined}
                        onClick={() => { setRolesFor(u); setPickedRoles([...u.roles]); }}>Roles</button>
                      {u.is_active && u.id !== me?.id && (
                        <button type="button" className="btn btn-sm"
                          disabled={deactivate.isPending && deactivate.variables?.id === u.id}
                          onClick={() => { if (window.confirm(`Deactivate ${u.username}? Their sessions are revoked immediately.`)) deactivate.mutate(u); }}>Deactivate</button>
                      )}
                      {!u.is_active && (
                        <button type="button" className="btn btn-sm"
                          disabled={reactivate.isPending && reactivate.variables?.id === u.id}
                          onClick={() => { if (window.confirm(`Reactivate ${u.username}? They can sign in again immediately.`)) reactivate.mutate(u); }}>Reactivate</button>
                      )}
                    </div></td>}
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}

      {(roles.data ?? []).length > 0 && (
        <div className="grid-2" style={{ marginTop: 20 }}>
          {(roles.data ?? []).map((r) => (
            <div className="card" key={r.id}>
              <div className="card-head"><div><h2>{r.name}</h2><div className="sub mono">{r.code}</div></div></div>
              <div className="sub">Access is enforced by the server for this role.</div>
            </div>
          ))}
        </div>
      )}

      {creating && (
        <Modal title="Create User" onClose={() => setCreating(false)}>
          <form onSubmit={submit}><div className="form-grid">
            <div className="field"><label htmlFor="user-username">Username</label>
              <input id="user-username" className="input mono" autoComplete="off" required aria-required="true"
                minLength={3} maxLength={64} value={form.username}
                onChange={(e) => setForm({ ...form, username: e.target.value })} />
              <span className="hint">3–64 characters, used to sign in.</span></div>
            <div className="field"><label htmlFor="user-employee">Employee ID (optional)</label>
              <input id="user-employee" className="input mono" autoComplete="off" value={form.employee_id}
                onChange={(e) => setForm({ ...form, employee_id: e.target.value })} /></div>
            <div className="field full"><label htmlFor="user-fullname">Full name</label>
              <input id="user-fullname" className="input" autoComplete="off" required aria-required="true"
                value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></div>
            <div className="field"><label htmlFor="user-email">Email (optional)</label>
              <input id="user-email" className="input" type="email" autoComplete="off" value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })} /></div>
            <PasswordField id="user-password" label="Temporary password" value={form.password}
              autoComplete="new-password" hint="Min 12 characters; user changes it on first sign-in."
              onChange={(v) => setForm({ ...form, password: v })} />
            <div className="field full"><span id="user-roles-label" style={{fontSize:12.5,fontWeight:600}}>Roles</span>{rolePicker(form.roles, (v) => setForm({ ...form, roles: v }))}</div>
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setCreating(false)}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={create.isPending || roles.isLoading || roles.isError}>{create.isPending ? 'Creating…' : 'Create User'}</button>
          </div></form>
        </Modal>
      )}

      {rolesFor && (
        <Modal title={`Roles — ${rolesFor.full_name}`} onClose={() => setRolesFor(null)}>
          <p className="muted small" style={{ marginTop: 0 }}>Backend RBAC updates immediately; the user’s next sign-in reflects the new access.</p>
          {rolePicker(pickedRoles, setPickedRoles)}
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setRolesFor(null)}>Cancel</button>
            <button type="button" className="btn btn-primary"
              disabled={setRoles.isPending || pickedRoles.length === 0 || roles.isLoading || roles.isError
                || [...pickedRoles].sort().join() === [...rolesFor.roles].sort().join()}
              onClick={() => setRoles.mutate()}>
              {setRoles.isPending ? 'Saving…' : 'Save Roles'}
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
