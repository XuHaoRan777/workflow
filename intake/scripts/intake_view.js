// 先展开目标本身和折叠的上级，再由浏览器定位。返回功能目录时收回长图。
function revealFlow(hash) {
  const target = document.getElementById(hash.slice(1));
  if (!target) return;
  if (target.id === "modules") {
    for (const panel of target.querySelectorAll("details[open]")) panel.open = false;
  }
  const panel = target.querySelector(":scope > details.support");
  if (panel) panel.open = true;
  for (let el = target; el; el = el.parentElement) {
    if (el.tagName === "DETAILS") el.open = true;
  }
  return target;
}
document.addEventListener("click", event => {
  const link = event.target.closest('a[href^="#"]');
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
  const target = revealFlow(link.hash);
  // 从普通关联点进入时，主黄标可能在另一张图，保留直接回到来处的入口。
  if (target?.matches("details.ask, #recommendations article")) {
    target.querySelector(".return-step")?.remove();
    if (link.matches(".related")) {
      const source = "#" + link.closest(".node").id;
      const links = target.querySelector(".links");
      if (links.querySelector("a")?.hash === source) return;
      const back = document.createElement("a");
      back.className = "return-step";
      back.href = source;
      back.textContent = "返回刚才的步骤";
      links.prepend(back);
    }
  }
});
const nav = document.querySelector(".review nav");
function measureNav() {
  nav.parentElement.style.setProperty("--nav-height", nav.offsetHeight + "px");
}
if (nav) {
  measureNav();
  if (window.ResizeObserver) new ResizeObserver(measureNav).observe(nav);
}
// 刷新后长图恢复折叠，之前的像素位置已失效，应按页面锚点重新定位。
if (nav && location.hash) history.scrollRestoration = "manual";
function followHash() {
  const target = revealFlow(location.hash);
  if (!target) return;
  target.scrollIntoView();
  // 键盘继续 Tab 时，从刚到达的标题或节点接着读。
  if (nav) {
    const focus = target.matches("details") ? target.querySelector("summary") : target;
    if (focus === target) focus.tabIndex = -1;
    focus.focus({preventScroll: true});
  }
}
window.addEventListener("hashchange", followHash);
followHash();

if (nav) {
  const links = [...nav.querySelectorAll("a")];
  function highlightSection() {
    const line = nav.getBoundingClientRect().bottom + 36;
    const bottom = window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 1;
    const active = bottom ? links[links.length - 1] : links.filter(link => {
      const section = document.getElementById(link.hash.slice(1));
      const rect = section.getBoundingClientRect();
      // 区块间隙仍属于上一个区块。只有嵌套的总图需要检查下边界。
      return rect.top <= line && (section.tagName !== "DETAILS" || (section.open && rect.bottom > line));
    }).pop() || links[0];
    for (const link of links) {
      if (link === active && !link.hasAttribute("aria-current")) link.setAttribute("aria-current", "location");
      if (link !== active) link.removeAttribute("aria-current");
    }
  }
  nav.parentElement.addEventListener("click", event => {
    const row = event.target.closest("section summary");
    if (!row || row.parentElement.open) return;
    const section = row.closest("#journey,section");
    if (nav.querySelector("[aria-current]").hash !== "#" + section.id ||
        row.getBoundingClientRect().top > window.innerHeight / 2) {
      requestAnimationFrame(() => row.parentElement.scrollIntoView());
    }
  });
  window.addEventListener("scroll", highlightSection, {passive: true});
  window.addEventListener("resize", highlightSection);
  document.addEventListener("toggle", highlightSection, true);
  highlightSection();
}

// 画相邻层的连线。跨层、回跳和跨模块的分支可由节点内的链接跟随。
function drawEdges(graph) {
  const area = graph.getBoundingClientRect();
  if (!area.width) return;
  const paths = [];
  for (const edge of graph.querySelectorAll(".edge")) {
    const source = edge.closest(".node");
    const target = document.getElementById(edge.hash.slice(1));
    if (!target || source.parentElement.nextElementSibling !== target.parentElement) continue;
    const from = source.getBoundingClientRect(), to = target.getBoundingClientRect();
    const bottom = source.parentElement.getBoundingClientRect().bottom;
    const top = target.parentElement.getBoundingClientRect().top;
    const wrappedFrom = from.bottom < bottom - 1, wrappedTo = to.top > top + 1;
    const x = from.left + from.width * (wrappedFrom ? .65 : .5) - area.left, y = from.bottom - area.top;
    const end = to.left + to.width * (wrappedTo ? .35 : .5) - area.left, limit = to.top - area.top - 3;
    const mid = (bottom + top) / 2 - area.top;
    // 窄屏同层换行时，沿外边缘绕过节点。上层从右边出，下层从左边进。
    const outgoing = wrappedFrom ? `V${y + 7}H${area.width - 5}` : "";
    const incoming = wrappedTo ? `H5V${limit - 10}` : "";
    paths.push(`M${x} ${y}${outgoing}V${mid}${incoming}H${end}V${limit}m-4 -5 4 5 4 -5`);
  }
  graph.querySelector("path").setAttribute("d", paths.join(" "));
}
for (const graph of document.querySelectorAll(".flow-graph")) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("fill", "none");
  path.setAttribute("stroke", "#848bb4");
  path.setAttribute("stroke-width", "1.6");
  svg.append(path);
  graph.append(svg);
  drawEdges(graph);
  if (window.ResizeObserver) new ResizeObserver(() => drawEdges(graph)).observe(graph);
}
