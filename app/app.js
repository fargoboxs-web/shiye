{
const I = () => api.state.issue, $ = i => document.getElementById(i);
const el = (t, p = {}, ...k) => { const e = document.createElement(t); for (const [a, v] of Object.entries(p)) a === 'style' ? e.style.cssText = v : a in e ? e[a] = v : e.setAttribute(a, v); e.append(...k.flat().filter(x => x != null && x !== false)); return e; };
const btn = (t, f, c = '', p = {}) => el('button', {type: 'button', textContent: t, className: c, onclick: f, ...p});
const sec = (h, ...k) => el('section', {}, h && el('h2', {textContent: h}), ...k);
const p = (t, c = '') => el('p', {textContent: t, className: c});
/* 发出一个动作；没做成就把原因说出来 */
const act = async (name, a, ok) => { try { await api.do(name, a); if (ok) toast(ok); return true; } catch (e) { toast(e.message); } };
const send = async (kind, file, key, ok) => { toast('正在传'); try { await api.upload(kind, file, key); toast(ok); } catch (e) { toast(e.message); } };
let tt;
const toast = (m, undo) => { $('toast').replaceChildren(el('span', {textContent: m}), undo ? btn('撤销', () => { $('toast').hidden = true; undo(); }) : ''); $('toast').hidden = false; clearTimeout(tt); tt = setTimeout(() => $('toast').hidden = true, 4500); };

/* ---- 页数：封面、目录、封底 3 页，每篇的估页，再补成 4 的倍数 ---- */
const live = () => I().pieces.filter(x => !x.off), opt = x => x.options[x.pick];
const total = () => { const n = 3 + live().reduce((a, x) => a + opt(x).pages, 0); return n + (4 - n % 4) % 4; };
const cn = d => { const D = '〇一二三四五六七八九', [y, m, a] = d.split('-').map(Number), t = n => n <= 10 ? (n === 10 ? '十' : D[n]) : (n < 20 ? '' : D[n / 10 | 0]) + '十' + (n % 10 ? D[n % 10] : ''); return [[...String(y)].map(c => D[c]).join('') + '年', t(m) + '月' + t(a) + '日']; };

/* ---- 那本书：没做好是蓝图，厚度就是页数，每篇一段颜色 ---- */
const STONES = [[66, 196, 30, 9], [128, 170, 25, 7.6], [196, 146, 21, 6.4], [236, 118, 16, 5], [214, 96, 11.5, 3.8], [240, 78, 8, 2.7]];
const coverArt = (ps, paper) => `<rect x="148" width="148" height="210" fill="${paper}"/>` + ps.map((x, i) => { const s = STONES[i]; return s ? `<ellipse cx="${s[0]}" cy="${s[1] + s[3] * .55}" rx="${s[2]}" ry="${s[3]}" fill="#c9971b"/><ellipse cx="${s[0]}" cy="${s[1]}" rx="${s[2]}" ry="${s[3]}" fill="${x.color}"/>` : ''; }).join('');
const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt()};`);
const title = name => `<g fill="#1e1d1a" style="font-family:var(--kai)"><text x="268" y="34" text-anchor="middle" style="font:22px var(--kai);fill:#1e1d1a">${esc(name.slice(0, 1))}</text><text x="268" y="58" text-anchor="middle" style="font:22px var(--kai);fill:#1e1d1a">${esc(name.slice(1))}</text></g>`;
function book() {
  const st = I().stage, ps = live(), done = st === 'done', n = done && I().pages || (ps.length ? total() : 0), t = Math.max(10, n * .5), k = .42, X = 34, Y = 34, W = 148, H = 210;
  let a = 0, edge = '';
  const face = (from, to, fill) => { const x0 = X + W + from * t, x1 = X + W + to * t, y0 = Y - from * t * k, y1 = Y - to * t * k;
    return `<path d="M${x0} ${y0}L${x1} ${y1}V${y1 + H}L${x0} ${y0 + H}Z" fill="${fill}"/><path d="M${X + from * t} ${y0}H${x0}L${x1} ${y1}H${X + to * t}Z" fill="${fill}" opacity=".78"/>`; };
  const sum = ps.reduce((s, x) => s + opt(x).pages, 0);
  for (const x of ps) { const b = a + opt(x).pages / sum; edge += face(a, b, x.color); a = b; }
  const o = done ? 'none' : 'currentColor', dash = n ? '' : 'stroke-dasharray="5 4"';
  const lines = `<g fill="none" stroke="${o}" stroke-width="1.4" ${dash}><rect x="${X}" y="${Y}" width="${W}" height="${H}"/><path d="M${X} ${Y}l${t} ${-t * k}h${W}v${H}l${-t} ${t * k}M${X + W} ${Y}l${t} ${-t * k}"/></g>`;
  const inner = done && I().pages ? `<image href="${api.page(I().date, 1)}" x="${X}" y="${Y}" width="${W}" height="${H}" preserveAspectRatio="none"/>` : done ? `<svg x="${X}" y="${Y}" width="${W}" height="${H}" viewBox="148 0 148 210" style="overflow:hidden">${coverArt(ps, I().paper)}${title(I().name)}</svg>`
    : `<rect x="${X}" y="${Y}" width="${W}" height="${H}" fill="var(--blue)"/>` + (n ? ps : I().books.filter(b => !b.off && st !== 'material')).map((x, i) => `<text x="${X + 14}" y="${Y + 34 + i * 25}" style="font-size:12.5px">${esc(n ? opt(x).title.slice(0, 10) : '《' + x.title + '》')}</text>`).join('');
  const dims = done ? '' : `<g stroke="currentColor" stroke-width=".8" opacity=".75"><path d="M${X} ${Y + H + 12}h${W}M${X} ${Y + H + 7}v10M${X + W} ${Y + H + 7}v10M${X - 12} ${Y}v${H}M${X - 17} ${Y}h10M${X - 17} ${Y + H}h10"/></g><text x="${X + W / 2}" y="${Y + H + 27}" text-anchor="middle">148 毫米</text><text transform="translate(${X - 18} ${Y + H / 2})rotate(-90)" text-anchor="middle">210 毫米</text>`;
  const pg = n ? `<text x="${X + W + t + 7}" y="${Y - t * k + 14}" style="font-weight:700;font-size:15px">${n} 页</text>` : '';
  $('book').innerHTML = `<svg viewBox="0 0 270 275" role="img" aria-label="${n ? `一本约 ${n} 页的小册子` : '一本还没有内容的小册子'}">${edge}${inner}${lines}${dims}${pg}</svg>`;
}

/* ---- 五步 ---- */
const STAGES = [['material', '材料'], ['books', '书单'], ['plan', '方案'], ['making', '做书'], ['done', '成书']];
const at = () => STAGES.findIndex(s => s[0] === I().stage);
const upload = (label, f, accept = '.epub,.pdf,.txt,.md') => el('label', {className: 'btn'}, label, el('input', {type: 'file', accept, onchange(e) { const x = e.target.files[0]; if (x) f(x); }}));
const ok = () => I().books.filter(b => !b.off && b.have);

const picked = () => I().from.filter(f => f.on), saved = () => picked().reduce((a, f) => a + f.n, 0);
const HERO = {
  material: () => [saved() ? `这段时间存了 ${saved()} 条` : '先放点材料进来', saved() ? '上一期之后的笔记和收藏都在这里。从里面找书，做成下一本。' : picked().length || I().wants.length ? '开始以后先去取笔记，再从里面找书。' : '在「来源」里接上你平时存东西的地方，或者在下面写一句想读什么。', btn('读这些，列书单', () => act('start'), 'go', {disabled: !picked().length && !I().wants.length})],
  books: () => [`找到 ${I().books.length} 本书`, `${ok().length} 本拿得到全文。去掉不想读的，缺的可以传电子书。`, btn('按这些书选篇', () => act('plan'), 'go', {disabled: ok().length < 1})],
  plan: () => [`${live().length} 篇，约 ${total()} 页`, total() < 80 ? '比 80 页薄一些，拿在手里会轻。可以换一篇长的，或者回书单加一本。' : total() > 100 ? '超过 100 页会偏重，可以减一篇。' : '厚度正好。', btn('就这么做', () => act('make'), 'go', {disabled: !live().length})],
  making: () => ['正在做书', '可以关掉手机，做好会在这里等你。', null],
  done: () => [`《${I().name}》做好了`, `${live().length} 篇，${I().pages || total()} 页，${cn(I().date).join('')}。`, [I().pages ? btn('翻一遍', () => flip(I().date, I().pages), 'go') : null, pdf(I().date)]],
};
const pdf = date => api.demo ? btn('下载 PDF', () => toast('这是流程样子，正式版从这里存下 PDF')) : el('a', {className: 'btn', href: api.pdf(date), textContent: '下载 PDF'});
/* 和拾页说话：每一期背后是同一个 agent 会话，点按钮能改的之外，都在这里用话说 */
const talk = hint => sec('跟拾页说', el('div', {className: 'talk'}, I().talk.map(m => p(m.text, m.me ? 'me' : 'quote'))), el('form', {onsubmit(e) { e.preventDefault(); const v = $('tell').value.trim(); if (v) act('tell', {text: v}).then(ok => { if (ok && $('tell')) $('tell').value = ''; }); }}, el('textarea', {id: 'tell', placeholder: hint, 'aria-label': '跟拾页说'}), btn('发给拾页', null, '', {type: 'submit'})));
const VIEW = {
  material: () => [
    el('div', {className: 'two', style: 'display:grid;gap:34px'},
      I().from.length > 0 && sec('从哪里取', el('div', {}, I().from.map(f => el('label', {className: 'check'}, el('span', {}, f.name, el('br'), el('span', {className: 'dim', textContent: `${f.n} 条` + (f.cost ? `　${f.cost}` : '')})), el('input', {type: 'checkbox', checked: f.on, onchange(e) { act('use', {id: f.id, on: e.target.checked}); }}))))),
      sec('还想读什么', el('form', {onsubmit(e) { e.preventDefault(); const v = $('want').value.trim(); if (v) act('want', {text: v}).then(ok => { if (ok && $('want')) $('want').value = ''; }); }}, el('textarea', {id: 'want', placeholder: '一本书、一个链接，或者最近在想的事', 'aria-label': '还想读什么'}), btn('放进这一期', null, '', {type: 'submit'})),
        el('div', {className: 'rows'}, I().wants.map(w => el('div', {className: 'item'}, el('div', {className: 'top'}, p(w.text, 'quote'), btn('去掉', () => act('unwant', {id: w.id}), 'plain'))))))),
    I().notes.length > 0 && sec('最近存的', el('div', {className: 'rows'}, I().notes.map(n => el('div', {className: 'item'}, el('div', {className: 'top'}, el('h3', {textContent: n.title}), el('span', {className: 'tag', textContent: `${n.src}　${n.on}`})), p(n.text, 'quote')))))],
  books: () => [
    I().themes.length > 0 && sec('你最近在意的', el('div', {className: 'chips'}, I().themes.map(([t, n]) => el('span', {textContent: `${t}　${n} 条`})))),
    sec('书单', el('div', {className: 'rows'}, I().books.map(b => el('div', {className: 'item' + (b.off ? ' off' : '')}, el('div', {className: 'top'}, el('h3', {textContent: `《${b.title}》　${b.author}`}), el('span', {className: 'tag' + (b.have ? '' : ' warn'), textContent: b.have || '没有全文'})),
      el('p', {}, el('span', {className: 'quote', textContent: b.why}), ' ', el('span', {className: 'dim', textContent: b.src})),
      el('div', {className: 'acts'}, !b.have && !b.off && upload('传这本的电子书', file => send('books', file, b.title, `《${b.title}》有全文了`)), btn(b.off ? '放回来' : '不要这本', () => act('book', {key: b.key, off: !b.off}), 'plain')))))),
    sec('加一本', el('form', {onsubmit(e) { e.preventDefault(); const v = $('add').value.trim(); if (v) act('add', {title: v}).then(ok => { if (ok && $('add')) $('add').value = ''; }); }}, el('input', {id: 'add', placeholder: '书名 作者', 'aria-label': '书名和作者'}), btn('加进书单', null, '', {type: 'submit'}))),
    talk('比如：这几本都太旧了，找一本这两年的')],
  plan: () => [
    sec('厚度', el('div', {className: 'thick'}, live().map(x => el('button', {type: 'button', style: `--c:${x.color};width:${opt(x).pages / 1.2}%`, title: opt(x).title, 'aria-label': `${opt(x).title}，${opt(x).pages} 页`, onclick() { $('p-' + x.key).scrollIntoView({behavior: 'smooth', block: 'center'}); }})))),
    sec('篇目', el('div', {className: 'rows'}, I().pieces.map((x, i) => el('div', {className: 'item piece' + (x.off ? ' off' : ''), id: 'p-' + x.key, style: `--c:${x.color}`}, el('i'), el('div', {className: 'top'}, el('h3', {textContent: opt(x).title}), el('span', {className: 'tag', textContent: `约 ${opt(x).pages} 页`})), p(`《${x.book}》　${x.author}`, 'dim'), p(opt(x).why, 'quote'),
      open === x.key && el('div', {className: 'opts'}, x.options.map((o, j) => el('label', {}, el('input', {type: 'radio', name: 'o-' + x.key, id: `o-${x.key}-${j}`, checked: j === x.pick, onchange() { open = null; act('pick', {key: x.key, i: j}); }}), el('span', {}, `${o.title}　约 ${o.pages} 页`, el('br'), el('span', {className: 'dim', textContent: o.why}))))),
      el('div', {className: 'acts'}, !x.off && x.options.length > 1 && btn(open === x.key ? '收起' : '换一章', () => { open = open === x.key ? null : x.key; draw(); }, 'plain'), !x.off && i > 0 && btn('往前挪', () => act('up', {key: x.key}), 'plain'), btn(x.off ? '放回来' : '不要这篇', () => act('drop', {key: x.key, off: !x.off}), 'plain')))))),
    talk('比如：第三篇太长，换成写雨夜的；整本再厚一点')],
  making: () => [sec('', el('div', {}, I().steps.map(s => el('div', {className: 'step ' + s.state}, el('span'), el('b', {textContent: s.name}), p(s.note, 'dim')))))],
  done: () => [
    el('div', {className: 'two', style: 'display:grid;gap:34px'},
      I().names.length > 1 && sec('刊名', el('div', {className: 'pick'}, I().names.map(n => btn(n, () => act('name', {name: n}), '', {'aria-pressed': n === I().name}))), p('换了刊名，封面会跟着重排，约两分钟。', 'dim')),
      I().report.length > 0 && sec('检查过了', el('ul', {style: 'padding-left:1.2em'}, I().report.map(t => el('li', {textContent: t}))))),
    talk('比如：封面换个安静点的颜色；第二篇的导语重写'),
    sec('送去印', p('A5 胶装，封面覆哑膜。屏幕上的橙、绿、紫印出来会暗一点。')),
    sec('纸书到手以后', el('form', {onsubmit(e) { e.preventDefault(); const v = $('after').value.trim(); if (v) act('after', {text: v}, '记下了，做下一期之前会先读').then(ok => { if (ok && $('after')) $('after').value = ''; }); }}, el('textarea', {id: 'after', placeholder: '纸、厚度、颜色，哪篇不想读', 'aria-label': '对这本书的意见'}), btn('留给下一期', null, '', {type: 'submit'}))),
    el('div', {}, btn(api.demo ? '从头再走一遍' : '开始做下一期', () => { open = null; act('next'); scrollTo(0, 0); }))],
};
let open = null;

function issue() {
  const st = I().stage, busy = I().busy, [h, t, a] = HERO[I().stage]();
  $('say').querySelector('h1').textContent = busy || h; $('say').querySelector('p').textContent = busy ? '可以先去做别的，好了会停在下一步等你。' : I().error && st === 'making' ? '停在半路了。' : t;
  $('acts').replaceChildren(...(busy ? [] : [a].flat().filter(Boolean)));
  $('stages').replaceChildren(...STAGES.map(([k, n], i) => btn(n, () => { if (i < at()) { act('back', {stage: k}); scrollTo(0, 0); } }, '', {disabled: i > at() || !!busy || (k === 'making' && st !== k), ...(k === st ? {'aria-current': 'step'} : {})})));
  book(); const err = I().error && el('div', {className: 'talk'}, p(I().error, 'warn'), el('div', {}, btn('接着做', () => act('retry'))));
  return busy && st !== 'making' ? [sec('', el('div', {className: 'step now'}, el('span'), el('b', {textContent: busy}), p(api.demo ? '示例里几秒就好，真的要几分钟。' : '要几分钟。', 'dim')), el('div', {}, btn('停下来', () => act('stop'), 'plain')))] : [err, ...VIEW[st]()];
}
let edit = null;
const sources = () => [
  sec('来源', api.demo && p('这是流程样子，里面的内容都是示例。不要在这里填真的 key。', 'warn'), el('div', {className: 'rows'}, api.state.sources.map(s => el('div', {className: 'item'}, el('div', {className: 'top'}, el('h3', {textContent: s.name}), el('span', {className: 'tag', textContent: s.ok ? '已接上' : '没接'})), p(s.does), s.note && p(s.note, 'dim'),
    edit === s.id ? el('form', {autocomplete: 'off', onsubmit(e) { e.preventDefault(); const values = Object.fromEntries(s.ask.map((q, i) => [q.id, $(`f-${s.id}-${i}`).value])); toast('正在试连'); act('save', {id: s.id, values}, `${s.name}接上了`).then(ok => { if (ok) { edit = null; draw(); } }); }}, s.ask.map((q, i) => el('label', {}, q.label, el('input', {id: `f-${s.id}-${i}`, type: api.demo ? 'text' : 'password', autocomplete: 'off', readOnly: !!api.demo, value: api.demo ? '示例，不用填' : ''}), el('span', {className: 'dim', textContent: q.how}))), el('div', {className: 'acts'}, btn('存好并试连', null, 'go', {type: 'submit'}), btn('取消', () => { edit = null; draw(); }, 'plain')))
      : el('div', {className: 'acts'}, s.ask.length > 0 && btn(s.ok ? '换 key' : '接上', () => { edit = s.id; draw(); }, 'plain'), s.ok && s.ask.length > 0 && btn('断开', () => { act('off', {id: s.id}, `${s.name}断开了`); }, 'plain')))))),
  sec('笔记文件', p('没有对应来源的，把笔记导出成文件传上来：Markdown、文本、JSON、CSV 都行。', 'dim'), el('div', {}, upload('传笔记文件', file => send('inbox', file, '', '传好了'), '.md,.txt,.json,.jsonl,.csv,.html'))),
  sec('你的电子书', p('书库里没有的书，用你自己的 EPUB 或带文字的 PDF。', 'dim'), el('div', {className: 'rows'}, api.state.files.map(f => el('div', {className: 'item'}, el('h3', {textContent: f})))), el('div', {}, upload('传电子书', file => send('books', file, '', '传好了'))))];
const done = () => { return [sec('做好的', !api.state.done.length && p('做好的每一期都会留在这里，随时能翻。', 'dim'), el('div', {className: 'rows'}, api.state.done.map(d => el('div', {className: 'issue'}, el('img', {src: api.page(d.date, 1), alt: `《${d.name}》封面`}), el('div', {style: 'display:grid;gap:6px'}, el('h3', {style: 'font:26px/1.2 var(--kai);margin:0', textContent: d.name}), p(`${cn(d.date).join('')}　${d.n} 篇　${d.pages} 页`, 'dim'), el('div', {className: 'acts'}, btn('翻一遍', () => flip(d.date, d.pages)), pdf(d.date)))))))]; };

function flip(date, n) {
  const st = el('div', {id: 'strip', tabIndex: 0, 'aria-label': '每一页'}, Array.from({length: n}, (_, i) => el('figure', {}, el('img', {loading: 'lazy', src: api.page(date, i + 1), alt: `第 ${i + 1} 页`})))), go = d => st.scrollBy({left: d * st.clientWidth, behavior: 'smooth'}), no = el('span', {textContent: `1 / ${n}`});
  st.onscroll = () => { no.textContent = `${Math.round(st.scrollLeft / st.firstChild.offsetWidth) + 1} / ${n}`; };
  st.onkeydown = e => { const d = {ArrowLeft: -1, ArrowRight: 1}[e.key]; if (d) { e.preventDefault(); go(d); } };
  $('flip').replaceChildren(el('div', {className: 'bar'}, btn('关闭', () => $('flip').close()), no, el('span', {}, btn('‹', () => go(-1), '', {'aria-label': '上一页'}), btn('›', () => go(1), '', {'aria-label': '下一页'}))), st);
  $('flip').showModal(); st.focus();
}

let was = '';
function login() {
  $('hero').hidden = false; $('stages').hidden = $('tabs').hidden = true; $('hero').style.cssText = '';
  $('book').replaceChildren(); $('say').querySelector('h1').textContent = '拾页'; $('say').querySelector('p').textContent = api.locked ? '把你存下的东西，做成一本书。' : '正在打开'; $('acts').replaceChildren();
  $('view').replaceChildren(...(api.locked ? [el('form', {style: 'max-width:26em', onsubmit(e) { e.preventDefault(); api.login($('key').value).catch(x => toast(x.message)); }}, el('label', {}, '口令', el('input', {id: 'key', type: 'password', autocomplete: 'current-password'})), btn('打开', null, 'go', {type: 'submit'}))] : []));
}
function draw() {
  if (!api.state) return login();
  $('tabs').hidden = false;
  const v = {'#sources': 'sources', '#done': 'done'}[location.hash] || 'issue', key = v + I().stage + !!I().busy;
  const drafts = [...document.querySelectorAll('#view textarea,#view input[id]:not([type=radio],[type=checkbox])')].map(e => [e.id, e.value]), foc = document.activeElement?.id;
  $('hero').hidden = $('stages').hidden = v !== 'issue';
  const fin = I().stage === 'done'; $('hero').style.cssText = fin ? `--hero:${live()[0].color}` : '';
  $('view').replaceChildren(...{issue, sources, done}[v]().filter(Boolean));
  for (const a of document.querySelectorAll('#tabs a')) a.hash === '#' + v ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current');
  if (key === was) { for (const [i, x] of drafts) if (i && $(i) && !$(i).readOnly) $(i).value = x; if (foc) $(foc)?.focus({preventScroll: true}); }
  else if (was) scrollTo(0, 0);
  was = key;
}
api.on(draw); addEventListener('hashchange', draw); draw();
}
