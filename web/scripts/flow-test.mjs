// Real-API flow test: login (QE/Inspector) -> part -> inspection -> barcodes ->
// checkpoints -> submit -> review queue -> review decision -> dashboard.
// Usage: API_BASE=http://localhost:8001/api/v1 node scripts/flow-test.mjs
const BASE = process.env.API_BASE || 'http://localhost:8000/api/v1';
let step = 0;
const ok = (name, cond, extra='') => { step++; console.log(`${cond ? 'PASS' : 'FAIL'} ${step}. ${name} ${extra}`); if (!cond) process.exitCode = 1; };
async function req(path, { method='GET', token, body } = {}) {
  const res = await fetch(BASE + path, { method, headers: { 'Content-Type':'application/json', ...(token?{Authorization:`Bearer ${token}`}:{}) }, body: body?JSON.stringify(body):undefined });
  const data = await res.json().catch(()=>({}));
  return { status: res.status, data };
}
const stamp = Date.now().toString().slice(-6);
const qe = await req('/auth/login', { method:'POST', body:{ username:'qe01', password:'ChangeMe@123' } });
ok('QE login', qe.status===200 && !!qe.data.access_token, `roles=${qe.data.user?.roles}`);
const insp = await req('/auth/login', { method:'POST', body:{ username:'inspector01', password:'ChangeMe@123' } });
ok('Inspector login', insp.status===200);
const machines = await req('/machines?page_size=5', { token: insp.data.access_token });
ok('Machines list', machines.status===200 && machines.data.data.length>0, `total=${machines.data.total}`);
const part = await req('/parts', { method:'POST', token: qe.data.access_token, body:{ part_number:`PN-FLOW-${stamp}`, name:'Flow Test Part', revision_code:'A' } });
ok('QE creates part', part.status===201, part.data.part_number||JSON.stringify(part.data).slice(0,120));
const revId = part.data.revisions?.[0]?.id;
const grades = await req('/surface-grades', { token: insp.data.access_token });
const created = await req('/inspections', { method:'POST', token: insp.data.access_token, body:{ machine_id: machines.data.data[0].id, part_revision_id: revId, batch_lot:`LOT-${stamp}` } });
ok('Inspector creates inspection draft', created.status===201, `status=${created.data.status} cps=${created.data.checkpoints?.length}`);
const id = created.data.id;
if (grades.data?.[0]) await req(`/inspections/${id}`, { method:'PATCH', token: insp.data.access_token, body:{ surface_grade_id: grades.data[0].id } });
const bc = await req(`/inspections/${id}/barcodes`, { method:'PUT', token: insp.data.access_token, body:{ barcodes:[
  { barcode_type:'INTERNAL', value:`INT-${stamp}` }, { barcode_type:'EXTERNAL', value:`EXT-${stamp}` }, { barcode_type:'BIN_CARD', value:`BIN-${stamp}` } ] } });
ok('3 barcodes saved', bc.status===200 && bc.data.barcodes?.length===3);
const enabled = (created.data.checkpoints||[]).filter(c=>c.is_enabled);
const cp = await req(`/inspections/${id}/checkpoints`, { method:'PUT', token: insp.data.access_token, body:{ results: enabled.map(c=>({ checkpoint_id:c.checkpoint_id, result_value:'OK' })) } });
ok(`Checkpoints saved (${enabled.length} enabled)`, cp.status===200);
const sub = await req(`/inspections/${id}/submit`, { method:'POST', token: insp.data.access_token, body:{} });
ok('Submit decides status', sub.status===200, JSON.stringify(sub.data).slice(0,160));
const queue = await req('/reviews/queue?limit=100', { token: qe.data.access_token });
ok('Review queue reachable', queue.status===200, `open=${queue.data.data?.length}`);
const detail = await req(`/inspections/${id}`, { token: qe.data.access_token });
ok('QE reads inspection detail', detail.status===200, `${detail.data.inspection_number} ${detail.data.status}`);
if (['REJECTED','UNDER_REVIEW','PENDING'].includes(detail.data.status)) {
  const rv = await req(`/inspections/${id}/reviews`, { method:'POST', token: qe.data.access_token, body:{ action:'COMMENT', comment:'Flow test evidence check' } });
  ok('QE review comment', rv.status===200, JSON.stringify(rv.data).slice(0,120));
} else console.log('SKIP review action (status already decided:', detail.data.status, ')');
const dash = await req('/dashboard/summary', { token: qe.data.access_token });
ok('Dashboard summary', dash.status===200 && dash.data.total>=1, `total=${dash.data.total} approval=${dash.data.approval_rate}`);
const forbidden = await req('/dashboard/summary', { token: insp.data.access_token });
ok('Inspector blocked from dashboard (403)', forbidden.status===403);
console.log(process.exitCode ? 'FLOW TEST: FAILURES PRESENT' : 'FLOW TEST: ALL PASS');
