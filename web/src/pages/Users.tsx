import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, qs } from '../api';
import { useAuth } from '../auth';
import { ROLE_LABELS, can } from '../permissions';
import { EmptyState, ErrorState, Icon, Modal, PageHead, SkeletonRows, errText, initials, useToast } from '../ui';
import type { Page, Role, User } from '../types';

export default function Users() {
  const { user: me } = useAuth();
  const toast = useToast();
  const qc = useQueryClient();
  const manage = can(me, 'users:manage');
  const [creating, setCreating] = useState(false);
  const [rolesFor, setRolesFor] = useState<User | null>(null);
  const [pickedRoles, setPickedRoles] = useState<string[]>([]);
  const [form, setForm] = useState({ username: '', full_name: '', password: '', email: '', employee_id: '', roles: ['INSPECTOR'] });

  const users = useQuery({ queryKey: ['users'], queryFn: () => api<Page<User>>(`/users${qs({ page_size: 200 })}`) });
  const roles = useQuery({ queryKey: ['roles'], queryFn: () => api<Role[]>('/roles') });
  const invalidate = () => qc.invalidateQueries({ queryKey: ['users'] });

  const create = useMutation({
    mutationFn: () => api('/users', {
      method: 'POST',
      body: { username: form.username.trim(), full_name: form.full_name.trim(), password: form.password, email: form.email || null, employee_id: form.employee_id || null, roles: form.roles },
    }),
    onSuccess: () => {
      toast('success', `User ${form.username} created`); setCreating(false);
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

  function toggleRole(list: string[], code: string) {
    return list.includes(code) ? list.filter((r) => r !== code) : [...list, code];
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    if (form.username.trim().length < 3 || !form.full_name.trim() || form.password.length < 8) {
      toast('error', 'Username (min 3), full name and password (min 8) are required.'); return;
    }
    if (form.roles.length === 0) { toast('error', 'Pick at least one role.'); return; }
    create.mutate();
  }
  const rolePicker = (value: string[], onChange: (v: string[]) => void) => (
    <div className="chip-row">
      {(roles.data ?? []).map((r) => (
        <button key={r.code} type="button" aria-pressed={value.includes(r.code)} className={`chip ${value.includes(r.code) ? 'active' : ''}`}
          onClick={() => onChange(toggleRole(value, r.code))}>{r.name}</button>
      ))}
    </div>
  );

  return (
    <>
      <PageHead title="Users" sub={manage ? 'Create accounts, assign roles, deactivate access' : 'Read-only view for Quality Manager'}
        actions={manage ? <button type="button" className="btn btn-primary"
          onClick={() => { setForm({ username: '', full_name: '', password: '', email: '', employee_id: '', roles: ['INSPECTOR'] }); setCreating(true); }}>
          <Icon name="plus" size={15} /> Create User</button> : undefined} />

      {roles.isError && <ErrorState error={roles.error} onRetry={() => roles.refetch()} />}
      {(users.data?.total ?? 0) > (users.data?.data.length ?? 0) && (
        <div className="banner banner-warn"><Icon name="alert" size={18} />
          <div><b>Showing first {users.data?.data.length} of {users.data?.total} users</b></div>
        </div>
      )}
      {users.isLoading ? <SkeletonRows rows={6} />
        : users.isError ? <ErrorState error={users.error} onRetry={() => users.refetch()} />
        : (users.data?.data ?? []).length === 0
          ? <EmptyState icon="users" title="No users" hint="Seeded demo users appear here after backend startup." />
          : (
            <div className="table-wrap"><table>
              <thead><tr><th>User</th><th>Employee ID</th><th>Roles</th><th>Status</th><th style={{ textAlign: 'right' }}>Actions</th></tr></thead>
              <tbody>
                {(users.data?.data ?? []).map((u) => (
                  <tr key={u.id} style={u.is_active ? undefined : { opacity: 0.55 }}>
                    <td>
                      <div style={{ display: 'flex', gap: 11, alignItems: 'center' }}>
                        <span className="avatar">{initials(u.full_name)}</span>
                        <span><div className="td-main">{u.full_name}{u.id === me?.id && <span className="tag">you</span>}</div>
                        <div className="td-sub">@{u.username}{u.email ? ` · ${u.email}` : ''}{u.must_change_password ? ' · must change password' : ''}</div></span>
                      </div>
                    </td>
                    <td className="mono">{u.employee_id ?? '—'}</td>
                    <td>{u.roles.map((r) => <span key={r} className="tag">{ROLE_LABELS[r] ?? r}</span>)}</td>
                    <td><span className={`pill ${u.is_active ? 'pill-ok' : 'pill-ng'}`}><><i className="pill-dot" />{u.is_active ? 'Active' : 'Deactivated'}</></span></td>
                    <td><div className="row-actions">
                      {manage && <button type="button" className="btn btn-sm" onClick={() => { setRolesFor(u); setPickedRoles([...u.roles]); }}>Roles</button>}
                      {manage && u.is_active && u.id !== me?.id && (
                        <button type="button" className="btn btn-sm" disabled={deactivate.isPending}
                          onClick={() => { if (window.confirm(`Deactivate ${u.username}? Their sessions are revoked immediately.`)) deactivate.mutate(u); }}>Deactivate</button>
                      )}
                    </div></td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          )}

      {(roles.data ?? []).length > 0 && (
        <div className="grid-2" style={{ marginTop: 20 }}>
          {(roles.data ?? []).map((r) => (
            <div className="card" key={r.id}>
              <div className="card-head"><div><h2>{r.name}</h2><div className="sub mono">{r.code} · {r.permissions.length} permissions</div></div></div>
              <div>{r.permissions.map((p) => <span key={p} className="tag mono">{p}</span>)}</div>
            </div>
          ))}
        </div>
      )}

      {creating && (
        <Modal title="Create User" onClose={() => setCreating(false)}>
          <form onSubmit={submit}><div className="form-grid">
            <div className="field"><label htmlFor="user-username">Username</label>
              <input id="user-username" className="input mono" autoComplete="off" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} /></div>
            <div className="field"><label htmlFor="user-employee">Employee ID</label>
              <input id="user-employee" className="input mono" value={form.employee_id} onChange={(e) => setForm({ ...form, employee_id: e.target.value })} /></div>
            <div className="field full"><label htmlFor="user-fullname">Full name</label>
              <input id="user-fullname" className="input" autoComplete="off" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></div>
            <div className="field"><label htmlFor="user-email">Email (optional)</label>
              <input id="user-email" className="input" type="email" autoComplete="off" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></div>
            <div className="field"><label htmlFor="user-password">Temporary password</label>
              <input id="user-password" className="input" type="password" autoComplete="new-password" value={form.password}
                onChange={(e) => setForm({ ...form, password: e.target.value })} />
              <span className="hint">Min 8 characters; user changes it on first sign-in.</span></div>
            <div className="field full"><label>Roles</label>{rolePicker(form.roles, (v) => setForm({ ...form, roles: v }))}</div>
          </div>
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setCreating(false)}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={create.isPending}>{create.isPending ? 'Creating…' : 'Create User'}</button>
          </div></form>
        </Modal>
      )}

      {rolesFor && (
        <Modal title={`Roles — ${rolesFor.full_name}`} onClose={() => setRolesFor(null)}>
          <p className="muted small" style={{ marginTop: 0 }}>Backend RBAC updates immediately; the user’s next sign-in reflects the new access.</p>
          {rolePicker(pickedRoles, setPickedRoles)}
          <div className="modal-foot">
            <button type="button" className="btn" onClick={() => setRolesFor(null)}>Cancel</button>
            <button type="button" className="btn btn-primary" disabled={setRoles.isPending || pickedRoles.length === 0} onClick={() => setRoles.mutate()}>
              {setRoles.isPending ? 'Saving…' : 'Save Roles'}
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
