# 视觉检查脚本

浏览器测试共用[第三段](#三-实现页)和[第四段](#四-实现页断言)。做对比页或查动效时，[默认流程](visual.md)只取[本地对比页与动效检查](#本地对比页与动效检查)，[Oil 版](visual-oil.md)只取[第五段](#五-oil-专项)。前两段可独立检查 Figma 页面稿和组件。

早期检查在 FloorWalk Mobile 上找到了看图漏掉的问题。浏览器样例由[仓库测试](../tests/test_visual_check.py)直接读取。

| 脚本 | 查什么 | 哪一步用 |
| --- | --- | --- |
| 一 Figma 页面稿 | 帧宽和帧高、底色、底栏贴不贴底、文字重叠、文字出界、辅助帧混在稿里、没绑变量的颜色、没用文字样式的文字、画在组件外的图元、每个页面顶部用的是哪个组件、有没有底栏 | 交付或评审 Figma 页面稿时 |
| 二 组件对清单 | 每个组件实际有的变体，和确认清单比，报出缺的 | 交付组件库前或补充组件后 |
| 三 实现页 | 横滚、操作被截、文字裁切与重叠、标题样式与字体加载线索、触控目标、调色板 | 首片和铺开的受影响状态 |
| 四 实现页断言 | 缺测、空白、越界、指定下限和关键操作结果 | 复用项目浏览器测试 |
| 本地对比页与动效检查 | 离线对比页、常规和减少动态效果下的操作回放 | 默认流程选方向或验动效时 |
| 五 Oil 专项 | 对比页尺寸、不同输入的截图方式、动效报告 | 仅用到对应付费技能时 |

读结果时注意

- Figma 的 `overlap` 和 `overlapAcrossLayers` 分别报同层和跨层相交。浏览器的 `overlap` 不区分层级，浮层覆盖背景时结合截图判断。
- `clipped` 在可滚动的容器里会误报（内容本来就比容器长），把容器的名字写进 `scrollName` 就跳过。
- `drawnOutsideInstance` 高，说明页面是直接画出来的，没用库里的组件，到还原时对不上代码组件。
- `hiddenInScroll` 是可点的东西被横向滚动容器截在外面：页面本身不溢出，`hScroll` 也不报，但那几个操作要往右滑才看得见、点得到。窄档的宽表格最常中（LC-017 R13：390 的列表只露出名称一列）。报了就改成窄档不横向滚动的排法（卡片、隐藏次要列），不是加一句提示。
- `topBar`、`navUse` 一个页面出现两种取值（如「有底栏 / 无底栏」），说明同一页的不同状态帧结构不一致。
- 信息量、业务文字、可访问名称和操作后的真实结果要对照项目规格与测试核实。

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

根据已确认的组件清单，把每个组件需要的变体填进 `expect`，交给 `use_figma`。调之前加载 figma-use。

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

在浏览器或 Expo Web 里用 `await page.evaluate(scan)` 执行下面的脚本文本。先等当前状态、字体和过渡稳定，在点击或自动滚动前采集。只配置本次要查的项。`palette` 从项目变量生成。

```js
(() => {
  const CFG = {
    headingFont: null,        // 要求加载的 @font-face 字族，如 /WenKai|文楷/i，系统字体留空
    headingMinWeight: 600,    // 标题 CSS 字重下限
    minTouch: 0,              // 0 不查。设为正数即执行硬下限，例如移动端 44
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
  const familyName = value => value.trim().replace(/^["']|["']$/g, '');
  const faces = CFG.headingFont ? [...document.fonts]
    .filter(f => f.status === 'loaded' && CFG.headingFont.test(familyName(f.family)))
    .map(f => familyName(f.family).toLowerCase()) : [];
  const leaves = [];
  for (const el of document.body.querySelectorAll('*')) {
    // 包括透明祖先。不能先用 seen 跳过被滚动区完全裁掉的真实操作。
    if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) continue;
    const s = getComputedStyle(el);
    const control = el.matches('button, a, [role=button], [role=tab], [role=menuitem], input, select, textarea')
      && !el.closest('[inert]');
    // 操作被横向滚动容器截掉：页面本身不溢出，但要往右滑才看得到、点得到（LC-017 R13）
    if (control) {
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
      if (CFG.headingFont) {
        const loaded = s.fontFamily.split(',').some(x => faces.includes(familyName(x).toLowerCase()));
        if (!loaded || !document.fonts.check(`${s.fontWeight} ${s.fontSize} ${s.fontFamily}`, el.innerText))
          add('fontNotLoaded', `「${label(el)}」未确认指定字族已加载，声明为 ${s.fontFamily.slice(0, 40)}`);
      }
    }
    if (CFG.minTouch > 0 && control) {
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

`document.fonts.check` 在字体缺失、回退到系统字体时也可能返回真。这里同时查已加载的字族，仍不能证明某个字形、字重实际用了哪份文件。关键字形、重复标题与品牌要看真实渲染。原生字体、安全区和手势另用设备验证。

## 四 实现页断言

事先从 AC 列出预期路由、状态和视口，不能从采集结果反推。先确认登录态、路由、关键内容与状态，再为第三段结果标状态名。同一路径的不同角色、查询或哈希视图用不同状态名并断言实际内容。截图、脚本或断言失败由测试进程非零退出，沿用项目的 `gate.py`。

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
      if (required.has(name) || name === 'smallTouch') throw new Error(issue);
      warnings.push(issue);
    }
  }
  if (pending.size) throw new Error('缺测 ' + [...pending].join(', '));
  return warnings;
}
```

主视口加受影响断点的前一像素、断点、后一像素。例如 768 扫 767、768、769。只有依赖这个断点的状态需要加扫，截图留代表画面、明显差异与失败样例。

```js
function visualWidths(main, breakpoints) {
  return [...new Set([main, ...breakpoints.flatMap(b => [b - 1, b, b + 1])])];
}
```

关键操作单独验证。页面其他文字可见时，整体扫描无法证明这个按钮也可见。先查目标及祖先透明度和水平位置，纵向允许正常滚动。

```js
function assertActionVisible(el) {
  const r = el.getBoundingClientRect();
  if (!el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) || el.closest('[inert]')
      || !r.width || !r.height || r.left < -1 || r.right > document.documentElement.clientWidth + 1)
    throw new Error('操作不可见或横向越界');
}
```

以下 Playwright 例子验证查看详情。把路径、目标和结果换成获准的测试交互。已有用例就把采集插在点击前，不重走一遍。

```js
const widths = visualWidths(1440, [768]);
const expected = widths.map(width => ({ url: '/items', state: '有数据', viewport: width + '×900' }));
const reports = [];
for (const width of widths) {
  await page.setViewportSize({ width, height: 900 });
  await page.goto('/items');
  const action = page.getByRole('row').filter({ hasText: '订单 123' }).getByRole('button', { name: '查看详情' });
  const result = page.getByRole('dialog', { name: '订单 123' });
  await expect(result).toBeHidden();
  await expect(action).toBeVisible();
  await expect(action).toBeEnabled();
  await page.evaluate(() => document.fonts.ready.then(() => true));
  reports.push({ state: '有数据', ...await page.evaluate(scan) });
  await action.evaluate(assertActionVisible);
  await action.click();
  await expect(result).toBeVisible();
}
for (const issue of assertVisual(expected, reports)) console.warn(issue);
```

默认阻断缺测、无文本、整页横滚、操作横向被截和已设置的触控下限。若 AC 要求 44，第三段设 `minTouch: 44`，第四段用 `assertVisual(expected, reports, ['smallTouch'])`，漏开检查也会报错。其他硬要求同样加入 `strict`。其余告警看图判断。纯画布用项目自己的渲染断言。

`trial: true` 只做点击预检。保存要重新打开核对，上传失败后重试要验证内容保留、结果不重复。涉及真实扣费、发送或删除，只在获准的环境和范围内操作。

## 本地对比页与动效检查

### 离线对比页

本地 HTML 和获准的测试地址用项目浏览器在相同视口、相同数据和状态下截首屏，等字体和主区域稳定。静态稿用导出的原图。按下列 Python 3 示例合成单个 HTML，现状可作为第一项。标题写明取舍，核对图片都能打开。总览只看方向，勾选原图后检查细节。含项目截图的文件仅在获准范围内分享。

```python
from base64 import b64encode
from html import escape
from pathlib import Path

def write_comparison(out, shots):
    figures = []
    for label, path in shots:
        path = Path(path)
        kind = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp"}[path.suffix.lower()]
        data = b64encode(path.read_bytes()).decode("ascii")
        if not data:
            raise ValueError(f"空图片 {path}")
        title = escape(label)
        figures.append(f'<figure><figcaption>{title}</figcaption><div>'
                       f'<img alt="{title}" src="data:image/{kind};base64,{data}"></div></figure>')
    if len(figures) < 2:
        raise ValueError("至少需要两张图")
    with Path(out).open("x", encoding="utf-8") as file:
        file.write("""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>方向对比</title>
<style>
body{font:16px/1.5 system-ui;margin:3vw;background:#f4f5f7;color:#20262e}
main{display:grid;gap:20px;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr))}
figure{margin:0;min-width:0}figcaption{margin:1em 0 .5em;font-weight:600}
div{overflow:auto}img{display:block;max-width:100%}
input:checked~main{display:block}input:checked~main img{max-width:none}
</style><h1>方向对比</h1><input type="checkbox" id="full"><label for="full">查看原图</label>
<main>""" + "".join(figures) + "</main></html>")

# 在本轮素材目录执行，按实际文件替换。
# write_comparison("compare.html", [("A · 筛选常驻", "a.png"), ("B · 内容优先", "b.png")])
```

### 动效与中断

优先复用已有浏览器用例和录制。下面用 Python Playwright 的同步接口，传入已启动的浏览器、新输出目录和项目的测试函数。测试函数负责准备安全样例、真实触发操作、核对结果与恢复。两种偏好分别从相同初态开始。示例用弹窗，按项目改入口、定位和断言。

```python
from pathlib import Path
from playwright.sync_api import expect

def trace_motion(browser, out, exercise, width=1440, height=900):
    out = Path(out)
    out.mkdir(parents=True)
    for mode in ("no-preference", "reduce"):
        with browser.new_context(viewport={"width": width, "height": height},
                                 reduced_motion=mode) as context:
            context.tracing.start(screenshots=True, snapshots=True)
            try:
                exercise(context.new_page(), mode)
            finally:
                context.tracing.stop(path=out / f"{mode}.zip")

def check_details(page, mode):
    page.goto("http://localhost:3000/items")
    reduced = page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches")
    if reduced != (mode == "reduce"):
        raise AssertionError("动态效果偏好未生效")
    row = page.get_by_role("row").filter(has_text="订单 123")
    opener = row.get_by_role("button", name="查看详情")
    dialog = page.get_by_role("dialog", name="订单 123")
    expect(dialog).to_be_hidden()
    opener.click()
    expect(dialog).to_be_visible()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(opener).to_be_focused()

# trace_motion(browser, "motion-01", check_details)
```

用 `playwright show-trace <本轮目录>/<偏好>.zip` 在本地回放，检查进入、快速关闭、焦点归还、滚动锁释放，以及减少动态效果时是否移除非必要移动。回放是采样，短过渡看不清时另用慢放或性能录制。操作断言通过只证明行为，没看到的动画标为未验证。录制可能包含页面和请求数据，使用脱敏样例，保存在忽略目录。

## 五 Oil 专项

### 只在出对比页时

用 `python <oil-ui-pro>/scripts/build_explorer.py manifest.json`。在清单里显式指定主视口，修改已有候选后用 `--force` 更新本轮对比页。示例中桌面为 1440×900，手机换成 390×844，截图的 `--size` 同步改。Oil 0.38.0 的桌面对比页默认 1280 宽，截图的 `desktop` 默认 1440。

```json
{"nativeViewport":"1440x900","candidates":[{"source":"a.html"},{"source":"b.html"}]}
```

在候选目录按输入类型选一行。依次为本地 HTML、纯图、本机 URL。`<shoot>` 指 `<oil-ui-pro>/scripts/shoot.mjs`。图片用 `"kind": "image"`，按清单顺序拼原图。URL 逐项传实际地址，分目录输出。混合时分开处理，目录命令只找 HTML。

```text
node <shoot> . --size 1440x900 --thumb --out shots
node <shoot> --stitch a.webp --stitch b.webp --columns 1 --out shots
node <shoot> <URL> --size 1440x900 --out shots
```

确认本轮对比页与总览图可打开。`--thumb` 只看方向，不做可读性验收。

### 只在专项动效验收时

`oil-motion-effect` 0.38.0 在 Windows 目录联接下直接运行可能返回 0 却不出报告。用真实路径或下面的 Node 参数。复用已有检查时也核对本次输出。以下示例传入脚本路径、测试页完整 URL、视口、关键动作（如 `click:#open`）和本次新目录。

```python
import json
import subprocess
from pathlib import Path

def check_motion(script, url, viewport, action, out):
    out = Path(out).resolve()
    out.mkdir(parents=True)  # 禁止沿用上次报告
    subprocess.run(["node", "--preserve-symlinks-main", script, url,
                    "--viewport", viewport, "--action", action, "--out", out], check=True)
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    frames = [Path(a["sheet"]).resolve() for a in report["actions"]
              if a["action"] == action and a.get("sheet")]
    if (report["url"] != url or report["viewport"] != viewport
            or not any(p.parent == out and p.is_file() and p.stat().st_size for p in frames)):
        raise ValueError("动效报告与本次目标不符或缺关键动作逐帧图")
    return report
```

打开逐帧图，检查中断、拉伸、闪灭和衔接。自动体检 `--audit` 还要核对实际触发的项目，关注焦点归还、滚动锁和减少动态效果。未触发的交互标未验证。
