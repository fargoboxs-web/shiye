/* window.api：页面和后端（server/）之间的唯一一层。state 是后端给的全部状态，on(fn) 在它变了以后叫一声，
   do(动作, 参数) 发出一个动作。api.demo.js 是同一个形状的示例数据，不用后端也能把页面从头点到尾。 */
{
const subs = [], emit = () => subs.forEach(f => f());
let timer;
const call = async (path, body, raw) => {
  let r;
  try { r = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'X-Shiye': '1', ...(raw ? {} : {'Content-Type': 'application/json'})}, body: raw ? body : JSON.stringify(body)}); }
  catch { throw new Error('连不上服务器，看一下网络'); }
  const d = await r.json().catch(() => ({}));
  if (r.status === 401 && path !== '/api/enter') { api.state = null; api.locked = true; emit(); }
  if (!r.ok) throw new Error(d.error || '没有做成，再试一次');
  return d;
};
const take = d => { if (d.same) return; const first = !api.state; api.state = d; api.locked = false; if (first || JSON.stringify(d) !== take.last) emit(); take.last = JSON.stringify(d); };
const poll = async () => { clearTimeout(timer); if (!document.hidden) { try { take(await call(`/api/state?rev=${api.state?.rev ?? -1}`)); } catch {} } if (!api.locked) timer = setTimeout(poll, api.state?.issue.busy ? 2000 : 15000); };
window.api = {
  state: null, locked: false, on: f => subs.push(f),
  do: async (name, a = {}) => { take(await call('/api/do/' + name, a)); poll(); },
  upload: async (kind, file, key = '') => take(await call(`/api/upload/${kind}?` + new URLSearchParams({name: file.name, key}), file, true)),
  begin: async link => { await call('/api/begin', {link, invite: new URLSearchParams(location.search).get('i') || ''}); await poll(); },
  link: async () => `${location.origin}/#me=${(await call('/api/link', {})).token}`,
  forget: async () => { await call('/api/forget', {}); location.replace('/'); },
  page: (date, n) => `/pages/${date}/p${String(n).padStart(3, '0')}.webp`, pdf: date => `/api/pdf/${date}`,
};
/* 「我的链接」：换手机时打开它，钥匙放在 # 后面，不会进服务器日志，用完就从地址栏拿掉 */
const mine = location.hash.match(/^#me=(.+)$/);
(async () => {
  if (mine) { history.replaceState(null, '', '/'); try { await call('/api/enter', {token: mine[1]}); } catch {} }
  document.addEventListener('visibilitychange', () => document.hidden || poll()); poll();
})();
}
