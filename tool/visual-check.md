# 视觉检查脚本

前两段给 [Figma 路线](visual-figma.md)。[实现页](visual.md) 用第三段采集浏览器结果，第四段对照预期直接断言。检查不改画布或产品代码。

三段都在 FloorWalk Mobile 上验证过（2026-12-01）：Figma 页面稿六页、组件页一页、B 稿 HTML 三页。验证时查出了盲评连续几轮报「0 问题」没查到的东西。

| 脚本 | 查什么 | 哪一步用 |
| --- | --- | --- |
| 一 Figma 页面稿 | 帧宽和帧高、底色、底栏贴不贴底、文字重叠、文字出界、辅助帧混在稿里、没绑变量的颜色、没用文字样式的文字、画在组件外的图元、每个页面顶部用的是哪个组件、有没有底栏 | 步骤四每批交回前；审图时再跑一次 |
| 二 组件对清单 | 每个组件实际有的变体，和确认清单比，报出缺的 | 步骤三交回前；步骤四补了组件之后 |
| 三 实现页 | 页面横向滚动、操作被横向滚动截在外面、文字被截、文字重叠、标题字重和字体有没有真的渲染出来、触控目标太小、调色板之外的颜色 | visual.md 步骤二、三每批交回前（Figma 路线是步骤五、六） |
| 四 实现页断言 | 缺测、空白、横向溢出、操作被截及约定的额外检查 | 截图脚本或浏览器测试 |

读结果时注意：

- `overlap` 是同一个容器里的文字叠在一起，基本都是真问题。`overlapAcrossLayers` 是不同层的文字相交，弹窗、弹层、吸底操作栏盖住下面的内容都会报，逐条看一眼就行。
- `clipped` 在可滚动的容器里会误报（内容本来就比容器长），把容器的名字写进 `scrollName` 就跳过。
- `drawnOutsideInstance` 高，说明页面是直接画出来的，没用库里的组件，到还原时对不上代码组件。
- `hiddenInScroll` 是可点的东西被横向滚动容器截在外面：页面本身不溢出，`hScroll` 也不报，但那几个操作要往右滑才看得见、点得到。窄档的宽表格最常中（LC-017 R13：390 的列表只露出名称一列）。报了就改成窄档不横向滚动的排法（卡片、隐藏次要列），不是加一句提示。
- `topBar`、`navUse` 一个页面出现两种取值（如「有底栏 / 无底栏」），说明同一页的不同状态帧结构不一致。
- 脚本只报机械问题。信息和操作有没有丢、数据对不对，靠步骤四的对照表和数据规则核对，这里查不到。

## 一 Figma 页面稿

改 `CFG`，整段交给 `use_figma`，一个 Figma 页面调一次。调之前加载 figma-use。

```js
const CFG = {
  pageId: 'PAGE_ID',                        // 要检查的 Figma 页面节点 ID
  widths: [390],                            // 允许的帧宽；Web 写 [1440, 1024, 768] 这类
  minHeight: 844,                           // 帧高下限：短页面也不能低于一屏
  bg: '#FFFFFF',                            // 页面底色
  navName: /底栏|底部导航|Bottom ?Nav/i,      // 底栏（Web 是侧栏或顶栏）实例的名字
  ignore: /拼图|sheet|参照|导入/i,           // 不算页面稿的辅助帧
  scrollName: /可滚动|scroll/i,              // 内容本来就会超出的滚动容器
  maxExamples: 6,
};
const page = await figma.getNodeByIdAsync(CFG.pageId);
await figma.setCurrentPageAsync(page);
const hex = c => '#' + [c.r, c.g, c.b].map(v => Math.round(v * 255).toString(16).padStart(2, '0')).join('').toUpperCase();
const shown = (n, top) => { for (let p = n; p && p !== top; p = p.parent) { if (!p.visible || p.opacity === 0) return false; } return true; };
const inInstance = (n, top) => { for (let p = n.parent; p && p !== top; p = p.parent) { if (p.type === 'INSTANCE') return true; } return false; };
const chain = (n, top) => { const a = []; for (let p = n.parent; p; p = p.parent) { a.push(p); if (p === top) break; } return a; };
const out = { size: [], bg: [], nav: [], overlap: [], overlapAcrossLayers: [], clipped: [], stray: [] };
let rawFill = 0, noTextStyle = 0, drawn = 0, drawnOutsideInstance = 0;
const topBar = {}, navUse = {}, perPage = {};
const add = (k, s) => { if (out[k].length < CFG.maxExamples) out[k].push(s); out[k + 'Count'] = (out[k + 'Count'] || 0) + 1; };
const tops = page.children.filter(n => n.visible);
const frames = tops.filter(n => n.type === 'FRAME' && !CFG.ignore.test(n.name));
for (const n of tops) if (!frames.includes(n)) add('stray', `${n.type} ${n.name}`);
for (const f of frames) {
  const fb = f.absoluteBoundingBox;
  const key = f.name.split(/\s*[·・]\s*/)[0];            // 帧名写成「页面 · 状态」
  perPage[key] = (perPage[key] || 0) + 1;
  if (!CFG.widths.includes(Math.round(f.width)) || f.height < CFG.minHeight - 0.5) add('size', `${f.name} ${Math.round(f.width)}×${Math.round(f.height)}`);
  const fill = Array.isArray(f.fills) ? f.fills.find(p => p.visible !== false && p.type === 'SOLID') : null;
  if (!fill || hex(fill.color) !== CFG.bg) add('bg', `${f.name} ${fill ? hex(fill.color) : '无纯色填充'}`);
  const all = f.findAll(n => shown(n, f));
  const insts = all.filter(n => n.type === 'INSTANCE' && !inInstance(n, f) && n.absoluteBoundingBox);
  const first = insts.slice().sort((a, b) => a.absoluteBoundingBox.y - b.absoluteBoundingBox.y)[0];
  (topBar[key] = topBar[key] || {})[first ? first.name : '（没有组件实例）'] = 1;
  const navs = all.filter(n => n.type === 'INSTANCE' && CFG.navName.test(n.name));
  (navUse[key] = navUse[key] || {})[navs.length ? '有底栏' : '无底栏'] = 1;
  for (const nv of navs) {
    const b = nv.absoluteBoundingBox;
    if (b && (Math.abs(b.y + b.height - fb.y - fb.height) > 1 || Math.abs(b.x - fb.x) > 1 || Math.abs(b.width - fb.width) > 1))
      add('nav', `${f.name} 底栏 x${Math.round(b.x - fb.x)} 宽${Math.round(b.width)} 距帧底${Math.round(fb.y + fb.height - b.y - b.height)}`);
  }
  const texts = [];
  for (const n of all) {
    const outside = !inInstance(n, f);
    if (['TEXT', 'RECTANGLE', 'ELLIPSE', 'VECTOR', 'LINE'].includes(n.type)) { drawn++; if (outside) drawnOutsideInstance++; }
    if (outside && Array.isArray(n.fills) && n.fills.some(p => p.visible !== false && p.type === 'SOLID' && !(p.boundVariables && p.boundVariables.color))) rawFill++;
    if (n.type === 'TEXT') { if (outside && n.textStyleId === '') noTextStyle++; if (n.characters.trim() && n.absoluteBoundingBox) texts.push(n); }
  }
  for (const t of texts) {
    const b = t.absoluteBoundingBox;
    for (const p of chain(t, f)) {
      if (p.type === 'PAGE' || !('clipsContent' in p) || !p.clipsContent || !p.absoluteBoundingBox || CFG.scrollName.test(p.name)) continue;
      const c = p.absoluteBoundingBox;
      const over = Math.max(c.x - b.x, c.y - b.y, b.x + b.width - c.x - c.width, b.y + b.height - c.y - c.height);
      if (over > 2) { add('clipped', `${f.name}「${t.characters.trim().slice(0, 12)}」出界 ${Math.round(over)}px（${p.name}）`); break; }
    }
  }
  for (let i = 0; i < texts.length; i++) {
    const a = texts[i].absoluteBoundingBox;
    for (let j = i + 1; j < texts.length; j++) {
      const b = texts[j].absoluteBoundingBox;
      const w = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x);
      const h = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y);
      if (w <= 2 || h <= 2 || w * h < 0.3 * Math.min(a.width * a.height, b.width * b.height)) continue;
      const common = chain(texts[i], f).find(x => chain(texts[j], f).includes(x));
      add(common === f ? 'overlapAcrossLayers' : 'overlap', `${f.name}「${texts[i].characters.trim().slice(0, 10)}」×「${texts[j].characters.trim().slice(0, 10)}」`);
    }
  }
}
const flat = o => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, Object.keys(v).join(' / ')]));
return { page: page.name, frames: frames.length, perPage, ...out, rawFill, noTextStyle, drawn, drawnOutsideInstance, topBar: flat(topBar), navUse: flat(navUse) };
```

要对照测试依赖里的文字时，在 `return` 前加这一段，把某个页面全部可见文字列出来：

```js
const want = '登录';   // 帧名「页面 · 状态」里的页面名
const words = new Set();
for (const f of frames.filter(x => x.name.split(/\s*[·・]\s*/)[0] === want))
  for (const t of f.findAllWithCriteria({ types: ['TEXT'] })) if (shown(t, f) && t.characters.trim()) words.add(t.characters.trim());
// 再把 texts: [...words] 加进 return 的对象
```

## 二 组件对清单

把步骤一组件需求表里每个组件要的变体填进 `expect`，交给 `use_figma`。调之前加载 figma-use。

```js
const CFG = {
  pageId: 'COMPONENTS_PAGE_ID',     // 放主组件的那一页
  expect: {                         // 组件名 → 必须有的变体取值（出现在任何一个变体属性里都算）
    '输入框': ['空', '聚焦', '已填', '出错', '禁用'],
    '选择器': ['未选', '已选', '展开', '搜索无结果', '出错', '禁用'],
  },
};
const page = await figma.getNodeByIdAsync(CFG.pageId);
await figma.setCurrentPageAsync(page);
const sets = page.findAllWithCriteria({ types: ['COMPONENT_SET'] });
const singles = page.findAllWithCriteria({ types: ['COMPONENT'] }).filter(c => !c.parent || c.parent.type !== 'COMPONENT_SET');
const have = {};
for (const s of sets) {
  const vals = new Set();
  for (const d of Object.values(s.componentPropertyDefinitions)) if (d.type === 'VARIANT') d.variantOptions.forEach(v => vals.add(v));
  have[s.name] = [...vals];
}
for (const c of singles) { const k = c.name.split(/\s*\/\s*/)[0]; have[k] = have[k] || ['（单个组件，无变体）']; }
const missing = [];
for (const [name, want] of Object.entries(CFG.expect)) {
  if (!have[name]) { missing.push(`${name}：这一页没有这个组件`); continue; }
  const lack = want.filter(w => !have[name].some(h => h.includes(w)));
  if (lack.length) missing.push(`${name}：缺 ${lack.join('、')}（现有 ${have[name].join('、')}）`);
}
return { page: page.name, sets: sets.length, singles: singles.length, missing, notInList: Object.keys(have).filter(n => !(n in CFG.expect)) };
```

## 三 实现页

在浏览器页面里执行，返回 JSON。Playwright 里是 `await page.evaluate(脚本文本)`；Expo Web 也一样跑。每个视口宽度跑一次。

```js
(() => {
  const CFG = {
    headingFont: null,        // 标题该用的字体，如 /WenKai|文楷/i；不查写 null
    headingMinWeight: 600,    // 标题渲染出来的最小字重
    minTouch: 0,              // 触控目标下限：移动端写 44，桌面写 0 不查
    palette: null,            // 允许的颜色（'#RRGGBB' 数组，从样式变量文件生成）；不查写 null
    max: 8,
  };
  const out = { hScroll: null, cutText: [], overlap: [], thinHeading: [], fontNotLoaded: [], smallTouch: [], offPalette: [], hiddenInScroll: [] };
  const add = (k, s) => { out[k + 'Count'] = (out[k + 'Count'] || 0) + 1; if (out[k].length < CFG.max) out[k].push(s); };
  const label = el => (el.innerText || el.getAttribute('aria-label') || el.tagName).trim().replace(/\s+/g, ' ').slice(0, 14);
  // 透明度低于 0.5 的颜色不查：组件库的禁用态、悬停底常用半透明黑白，转成 #RRGGBB 会误报成 #000000（LC-019 R27）
  const hex = c => { const m = c.match(/rgba?\((\d+), (\d+), (\d+)(?:, ([\d.]+))?/); if (!m || (m[4] !== undefined && +m[4] < 0.5)) return null; return '#' + [m[1], m[2], m[3]].map(v => (+v).toString(16).padStart(2, '0')).join('').toUpperCase(); };
  // 元素真正露出来的矩形：被 overflow 不是 visible 的祖先裁掉的部分不算
  const seen = el => {
    const r = el.getBoundingClientRect();
    let box = { l: r.left, t: r.top, r: r.right, b: r.bottom };
    for (let p = el.parentElement; p; p = p.parentElement) {
      const s = getComputedStyle(p);
      if (s.overflowX === 'visible' && s.overflowY === 'visible') continue;
      const q = p.getBoundingClientRect();
      box = { l: Math.max(box.l, q.left), t: Math.max(box.t, q.top), r: Math.min(box.r, q.right), b: Math.min(box.b, q.bottom) };
    }
    return box.r - box.l > 1 && box.b - box.t > 1 ? box : null;
  };
  const doc = document.documentElement;
  if (doc.scrollWidth > doc.clientWidth + 1) out.hScroll = `页面横向滚动 ${doc.scrollWidth - doc.clientWidth}px`;
  const leaves = [];
  for (const el of document.body.querySelectorAll('*')) {
    const s = getComputedStyle(el);
    if (s.visibility === 'hidden' || s.display === 'none' || +s.opacity === 0) continue;
    // 操作被横向滚动容器截掉：页面本身不溢出，但要往右滑才看得到、点得到（LC-017 R13）
    if (el.matches('button, a, [role=button], [role=tab], [role=menuitem], input, select, textarea')) {
      const r = el.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) for (let p = el.parentElement; p; p = p.parentElement) {
        if (p.scrollWidth <= p.clientWidth + 1 || getComputedStyle(p).overflowX === 'visible') continue;
        const q = p.getBoundingClientRect();
        if (r.right > q.right + 1 || r.left < q.left - 1) {
          add('hiddenInScroll', `「${label(el)}」超出滚动区 ${Math.round(Math.max(r.right - q.right, q.left - r.left))}px`);
          break;
        }
      }
    }
    const box = seen(el);
    if (!box) continue;
    if ([...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) {
      leaves.push({ el, box });
      if (s.overflowX !== 'visible' && el.scrollWidth > el.clientWidth + 1) add('cutText', `「${label(el)}」文字宽 ${el.scrollWidth} 框宽 ${el.clientWidth}`);
      if (CFG.palette) { const c = hex(s.color); if (c && !CFG.palette.includes(c)) add('offPalette', `文字「${label(el)}」${c}`); }
    }
    if (CFG.palette) { const b = hex(s.backgroundColor); if (b && !CFG.palette.includes(b)) add('offPalette', `底色「${label(el)}」${b}`); }
    if (/^H[1-3]$/.test(el.tagName) || el.getAttribute('role') === 'heading') {
      if (+s.fontWeight < CFG.headingMinWeight) add('thinHeading', `「${label(el)}」字重 ${s.fontWeight}`);
      if (CFG.headingFont && !CFG.headingFont.test(s.fontFamily)) add('fontNotLoaded', `「${label(el)}」用的是 ${s.fontFamily.slice(0, 40)}`);
      else if (CFG.headingFont && !document.fonts.check(`${s.fontWeight} ${s.fontSize} ${s.fontFamily}`)) add('fontNotLoaded', `「${label(el)}」字重 ${s.fontWeight} 的字体文件没有加载`);
    }
    if (CFG.minTouch && el.matches('button, a, [role=button], [role=tab], input, select, textarea')) {
      const r = el.getBoundingClientRect();
      if (r.width < CFG.minTouch || r.height < CFG.minTouch) add('smallTouch', `「${label(el)}」${Math.round(r.width)}×${Math.round(r.height)}`);
    }
  }
  for (let i = 0; i < leaves.length; i++) for (let j = i + 1; j < leaves.length; j++) {
    const a = leaves[i], b = leaves[j];
    if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
    const w = Math.min(a.box.r, b.box.r) - Math.max(a.box.l, b.box.l), h = Math.min(a.box.b, b.box.b) - Math.max(a.box.t, b.box.t);
    const small = Math.min((a.box.r - a.box.l) * (a.box.b - a.box.t), (b.box.r - b.box.l) * (b.box.b - b.box.t));
    if (w > 2 && h > 2 && w * h > 0.3 * small) add('overlap', `「${label(a.el)}」×「${label(b.el)}」`);
  }
  const enabled = ['hiddenInScroll', 'cutText', 'overlap', 'thinHeading'];
  if (CFG.minTouch > 0) enabled.push('smallTouch');
  if (CFG.headingFont) enabled.push('fontNotLoaded');
  if (CFG.palette?.length) enabled.push('offPalette');
  return { url: location.pathname, viewport: `${innerWidth}×${innerHeight}`, texts: leaves.length, enabled, ...out };
})()
```

这一段查不了的：原生 App 里的渲染（字体、安全区、手势），那部分仍靠真机验收；一屏里重复的标题和品牌（LC-017 R21：顶栏、页面大标题、侧栏选中项都写「我的问卷」）。跑完还要自己看截图。

## 四 实现页断言

在项目现有的浏览器测试里使用。事先从 AC 列出预期路由、状态和视口，不能从已采集结果反推清单。对每个状态先断言关键内容已出现、对应操作可用，再将状态名和第三段的返回值放进结果数组。截图、脚本报错或断言失败由测试进程以非零退出码交给 `gate.py`。不要吞掉异常。

```js
function assertVisual(expected, reports, strict = []) {
  const checks = ['hiddenInScroll', 'cutText', 'overlap', 'thinHeading', 'fontNotLoaded', 'smallTouch', 'offPalette'];
  const required = new Set(['hiddenInScroll', ...strict]);
  for (const name of required) {
    if (!checks.includes(name)) throw new Error('未知检查 ' + name);
  }
  const key = ({ url, state, viewport }) => {
    if (typeof url !== 'string' || !url.startsWith('/') || typeof state !== 'string' || !state.trim()
        || !/^[1-9]\d*×[1-9]\d*$/.test(viewport)) throw new Error('缺路由、状态或视口');
    return JSON.stringify([url, state, viewport]);
  };
  const pending = new Set(expected.map(key));
  if (!pending.size || pending.size !== expected.length) throw new Error('预期清单为空或重复');
  const warnings = [];
  for (const report of reports) {
    const id = key(report);
    if (!pending.delete(id)) throw new Error('重复或意外结果 ' + id);
    if (!Number.isInteger(report.texts) || report.texts < 1) throw new Error('未检测到文字 ' + id);
    if (report.hScroll !== null) throw new Error(id + ' hScroll ' + report.hScroll);
    for (const name of required) {
      if (!Array.isArray(report.enabled) || !report.enabled.includes(name))
        throw new Error(id + ' 未启用 ' + name);
    }
    for (const name of checks) {
      const samples = report[name];
      const count = report[name + 'Count'] ?? samples?.length;
      if (!Array.isArray(samples) || !Number.isInteger(count) || count < samples.length)
        throw new Error(id + ' 结果不完整 ' + name);
      if (count === 0) continue;
      const issue = id + ' ' + name + ' ×' + count + ' ' + samples.join(' / ');
      if (required.has(name)) throw new Error(issue);
      warnings.push(issue);
    }
  }
  if (pending.size) throw new Error('缺测 ' + [...pending].join(', '));
  return warnings;
}
```

例如列表页要覆盖断点两侧，`scan` 为第三段脚本文本。把样例里的路径、状态和断言换成项目的真实交互。

```js
const expected = [768, 769].map(width => ({ url: '/items', state: '有数据', viewport: width + '×900' }));
const reports = [];
for (const width of [768, 769]) {
  await page.setViewportSize({ width, height: 900 });
  await page.goto('/items');
  const action = page.getByRole('button', { name: '查看详情' }).first();
  await expect(action).toBeVisible();
  await expect(action).toBeEnabled();
  reports.push({ state: '有数据', ...await page.evaluate(scan) });
  await action.click({ trial: true }); // 先采集，再验证能否点击，避免自动滚动掩盖被截问题。
}
for (const issue of assertVisual(expected, reports, ['cutText'])) console.warn(issue);
```

默认阻断缺测、无文本、整页横滚和操作横向被截。可根据已批准 AC 把其他项加入 `strict`，并在第三段启用相应参数，例如触控下限。其余告警结合截图判断并记录必要的例外。纯画布页面使用项目自身的渲染断言。遮挡、误跳转、操作缺失和观感仍要核对，工具不能替人决定审美。
