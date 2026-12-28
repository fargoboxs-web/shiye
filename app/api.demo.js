/* 前端只认 window.api：state 是当前的全部状态，on(fn) 在状态变了以后叫一声，do(动作, 参数) 发出一个动作。
   这个文件是示例数据，动作在浏览器里假装完成；接上后端时换成 api.http.js，页面代码不用动。 */
{
const S = {
  issue: {
    date: '2026-12-28', stage: 'material', busy: null,
    notes: [
      {src: '小红书', title: '晚饭后走一小时，不带手机', text: '走到第二十分钟，脑子里的事才开始自己排队。', on: '12 月 21 日'},
      {src: 'Get笔记', title: '语音：河边', text: '今天绕远路回家，河面上全是灯，想起中学背过的秦淮河。', on: '12 月 19 日'},
      {src: '小红书', title: '一个人去小城住两天', text: '不赶景点，只认一条路，来回走三遍。', on: '12 月 14 日'},
      {src: 'Get笔记', title: '摘抄', text: '郁达夫写桐庐那几篇，找来看。', on: '12 月 11 日'},
    ],
    from: [{id: 'getnote', name: 'Get笔记', n: 31, on: true}, {id: 'xiaohongshu', name: '小红书收藏', n: 12, on: true, cost: '这次约 0.02 美元'}],
    wants: [{id: 1, text: '想读点写夜里出门的'}],
    themes: [['散步和走路', 9], ['夜里的城市', 6], ['旧游记', 4]],
    books: [
      {key: 'by', title: '背影', author: '朱自清', why: '不赶景点，只认一条路，来回走三遍。', src: '小红书　12 月 14 日', have: '书库里有'},
      {key: 'yc', title: '野草', author: '鲁迅', why: '想读点写夜里出门的', src: '你自己写的', have: '书库里有'},
      {key: 'zj', title: '踪迹', author: '朱自清', why: '河面上全是灯，想起中学背过的秦淮河。', src: 'Get笔记　12 月 19 日', have: '书库里有'},
      {key: 'df', title: '达夫游记', author: '郁达夫', why: '郁达夫写桐庐那几篇，找来看。', src: 'Get笔记　12 月 11 日', have: '你的电子书'},
      {key: 'bl', title: '巴黎的鳞爪', author: '徐志摩', why: '一个人去小城住两天', src: '小红书　12 月 14 日', have: '书库里有'},
      {key: 'wd', title: '瓦尔登湖', author: '梭罗', why: '走到第二十分钟，脑子里的事才开始自己排队。', src: '小红书　12 月 21 日', have: ''},
    ],
    pieces: [], steps: [], talk: [], name: '信步', names: ['信步', '夜行', '近游'], error: null, pages: null, report: ['页码、目录、脚注都对得上', '没有印不出来的字', '有 5 段最后一行只剩一个字，不影响读'], paper: '#F4C542',
  },
  sources: [
    {id: 'claude', name: 'Claude', does: '做书的人。它在你的服务器上照拾页的规矩读笔记、选书、写导语、画封面、排 PDF。', ok: true, ask: [], note: '在服务器上登录一次就行，这里不用填。'},
    {id: 'getnote', name: 'Get笔记', does: '取最近 30 天的笔记和收藏。', ok: true, ask: [{label: 'API Key', how: '在 biji.com/openapi 建一个应用后生成'}, {label: 'Client ID', how: '和 API Key 在同一页'}], note: '只读，不改你账号里的东西。'},
    {id: 'xiaohongshu', name: '小红书公开收藏', does: '取你公开的收藏：正文、配图、视频逐字稿。', ok: true, ask: [{label: '小红书主页链接', how: '小红书 App 里「我」，右上角分享，复制链接。收藏要先设成公开'}, {label: 'TikHub 的 API Key', how: 'tikhub.io 注册并充值后生成'}], note: '每 6 条约 0.01 美元。会在你的 Get笔记 里新建带「小红书收藏」标签的笔记。'},
    {id: 'books', name: '书库', does: '按书名取整本电子书。', ok: false, ask: [{label: '书库的服务地址', how: '向给你书库的人要'}, {label: '书库的 key', how: '每人一个'}], note: ''},
  ],
  files: ['达夫游记.epub'],
  done: [{date: '2026-11-30', name: '来处', pages: 24, n: 3}],
};
/* 每本书里合适的章：第一个是默认选的 */
const CH = {
  by: [['荷塘月色', 4, '朱自清走得最近：从家门口绕荷塘一圈，回来时妻子已经睡熟。'], ['背影', 3, '写父亲送他上火车，穿过铁道去买橘子。'], ['儿女', 6, '写五个孩子吃饭、吵架和分开。']],
  yc: [['秋夜', 3, '鲁迅这一晚只走到后园，又回到桌前，看的是两株枣树和几只扑灯的小虫。'], ['好的故事', 3, '灯下打了个盹，看见坐小船经过的山阴道。'], ['影的告别', 2, '影子来向睡着的人告别。']],
  zj: [['桨声灯影里的秦淮河', 9, '一九二三年八月，朱自清和俞平伯同坐一条船，约好各写一篇。这是朱自清的那一篇。']],
  df: [['钓台的春昼', 9, '钓台就在邻近的桐庐，郁达夫二十年没有去，一九三一年避风头才走了这一趟。']],
  bl: [['我所知道的康桥', 11, '徐志摩说他在康桥真正过的日子只有一个春天，那时他独自住，骑车、撑船。']],
  wd: [['我生活的地方；我为何生活', 17, '梭罗讲他为什么搬到湖边，一天怎么过。'], ['村子', 5, '讲他夜里从村子走回林中的小屋。']],
};
const COLORS = {by: '#1F4E5F', yc: '#D1495B', zj: '#5B3A6B', df: '#2C7A6B', bl: '#B9421F', wd: '#7A5C1E'};
const START = structuredClone(S), subs = [];
const emit = () => subs.forEach(f => f());
const wait = ms => new Promise(r => setTimeout(r, ms));
const I = () => S.issue;
let run = 0;
const busy = async (lines, then) => { const id = ++run; for (const l of lines) { I().busy = l; emit(); await wait(1100); if (id !== run) return; } I().busy = null; then(); emit(); };
/* 真排过的只有五篇都在的《信步》，别的组合用画的封面 */
const settle = () => { const real = I().name === '信步' && I().pieces.map(p => p.off || p.pick ? '' : p.key).join() === 'by,yc,zj,df,bl'; I().pages = real ? 40 : null; S.done = START.done.slice(); if (real) S.done.unshift({date: I().date, name: '信步', pages: 40, n: 5}); };
const act = {
  want({text}) { I().wants.unshift({id: Date.now(), text}); },
  unwant({id}) { I().wants = I().wants.filter(w => w.id !== id); },
  use({id, on}) { I().from.find(f => f.id === id).on = on; },
  start() { return busy(['正在取这段时间的笔记', '正在读 43 条笔记', '正在找笔记里提到的书', '正在看哪些书拿得到'], () => { I().stage = 'books'; }); },
  book({key, off}) { I().books.find(b => b.key === key).off = off; },
  add({title}) { const [t, a = ''] = title.replace(/[《》]/g, ' ').trim().split(/\s+/); I().books.push({key: 'n' + Date.now(), title: t, author: a, why: '你点名要读的', src: '', have: ''}); },
  plan() { return busy(['正在拆书、看每一章的开头', '正在读候选的几章', '正在选篇、估页数', '正在写为什么选它'], () => {
    I().pieces = I().books.filter(b => !b.off && b.have && CH[b.key]).map(b => ({key: b.key, book: b.title, author: b.author, pick: 0, color: COLORS[b.key], options: CH[b.key].map(([title, pages, why]) => ({title, pages, why}))}));
    I().stage = 'plan'; }); },
  pick({key, i}) { I().pieces.find(p => p.key === key).pick = i; },
  drop({key, off}) { I().pieces.find(p => p.key === key).off = off; },
  up({key}) { const a = I().pieces, i = a.findIndex(p => p.key === key); if (i > 0) a.splice(i - 1, 0, a.splice(i, 1)[0]); },
  async make() {
    const id = ++run; I().stage = 'making';
    I().steps = [['翻译', '这一期都是中文，不用译'], ['写导语和脚注', '每篇一段导语、三到五条脚注'], ['定刊名', '从这几篇里想出三个，先用第一个'], ['画封面', '一篇一块石头，一块一个颜色'], ['排版', '排成 A5，自动调版面，约两分钟'], ['质检', '逐页量字号、空白、页码']].map(([name, note]) => ({name, note, state: 'wait'}));
    for (const s of I().steps) { s.state = 'now'; emit(); await wait(1300); if (id !== run) return; s.state = 'ok'; }
    I().stage = 'done'; settle(); emit(); },
  tell({text}) { I().talk.push({me: true, text}); emit(); setTimeout(() => { I().talk.push({text: '（样子里先到这一步。正式版里，拾页会照这句话改好，再把改过的书单、方案或封面放回这一页。）'}); emit(); }, 900); },
  name({name}) { I().name = name; settle(); },
  back({stage}) { run++; I().busy = null; I().stage = stage; },
  next() { run++; Object.assign(S, structuredClone(START)); },
  after() {}, stop() { run++; I().busy = null; }, retry() {},
  save({id}) { S.sources.find(s => s.id === id).ok = true; },
  off({id}) { S.sources.find(s => s.id === id).ok = false; },
};
window.api = {
  demo: true, state: S, on: f => subs.push(f), do: async (a, x = {}) => { act[a](x); emit(); },
  upload: async (kind, file, key) => { if (kind === 'books') { if (key) I().books.find(b => b.title === key).have = '你的电子书'; if (!S.files.includes(file.name)) S.files.push(file.name); } emit(); },
  page: (date, n) => `pages/${date}/p${String(n).padStart(3, '0')}.webp`,
};
}
