// Helpers shared by the suite's screens (not used by the payments screen).
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

async function api(path, body){
  const opts = body === undefined ? {cache:'no-store'}
    : {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)};
  const res = await fetch(path, opts);
  const data = await res.json();
  if(!res.ok) throw new Error(data.error || res.statusText);
  return data;
}
const fail = e => popup('Something went wrong', e.message || String(e));

// ask(): a question with Cancel. popup(): a message with OK.
const ask = (title, message, text, run) => popup(title, message, [{text, cls:'red', run}], {text:'Cancel'});

// Saved passwords: hidden until "Show passwords" is ticked; Copy works either way.
let revealed = null;
function secretCell(kind, key, field, saved){
  if(!saved) return '—';
  const text = revealed?.[key]?.[field];
  return `<span class="mono">${text ? esc(text) : '••••••'}</span> <button class="btn small" data-copy="${esc(key)}" data-kind="${kind}" data-field="${field}">Copy</button>`;
}
async function reveal(kind, on){
  revealed = on ? (await api('/api/secrets', {kind})).all : null;
}
async function copySecret(button){
  const {kind, copy: key, field} = button.dataset;
  try{
    const value = revealed?.[key]?.[field] ?? (await api('/api/secrets', {kind, key, field})).value;
    try{ await navigator.clipboard.writeText(value); }
    catch(e){ popup('Copy it from here', value); return; }
    button.textContent = 'Copied ✓';
    setTimeout(() => button.textContent = 'Copy', 1500);
  }catch(e){ fail(e); }
}

function popup(title, message, buttons, close){
  const el = document.createElement('div');
  el.className = 'overlay';
  el.innerHTML = `<div class="modal"><h3>${esc(title)}</h3><div class="pre">${esc(message)}</div><div class="actions"></div></div>`;
  const bar = el.querySelector('.actions');
  [...(buttons || []), close || {text:'OK', cls:'red'}].forEach(b => {
    const btn = document.createElement('button');
    btn.className = 'btn ' + (b.cls || '');
    btn.textContent = b.text;
    btn.onclick = () => { el.remove(); b.run && b.run(); };
    bar.appendChild(btn);
  });
  document.body.appendChild(el);
}
