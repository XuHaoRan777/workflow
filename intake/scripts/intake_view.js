// 只连相邻的两层。折行、回跳和跨模块的分支都能通过节点内的链接跟随。
function drawEdges(graph) {
  const area = graph.getBoundingClientRect();
  const paths = [];
  for (const edge of graph.querySelectorAll(".edge")) {
    const source = edge.closest(".node");
    const target = document.getElementById(edge.hash.slice(1));
    if (!target || source.parentElement.nextElementSibling !== target.parentElement) continue;
    const from = source.getBoundingClientRect(), to = target.getBoundingClientRect();
    const bottom = source.parentElement.getBoundingClientRect().bottom;
    const top = target.parentElement.getBoundingClientRect().top;
    if (from.bottom < bottom - 1 || to.top > top + 1) continue;
    const x = from.left + from.width / 2 - area.left, y = from.bottom - area.top;
    const end = to.left + to.width / 2 - area.left, limit = to.top - area.top - 3;
    paths.push("M" + x + " " + y + "V" + (y + limit) / 2 + "H" + end + "V" + limit + "m-4 -5 4 5 4 -5");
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

const output = document.getElementById("output");
const result = document.getElementById("result");
const message = document.getElementById("message");
document.addEventListener("input", () => { output.hidden = true; });
// 同一决定可能出现在多个模块，始终保留黄标，直到用户在对话中确认并重新生成页面。
function showDraft(ask, value) {
  for (const link of document.querySelectorAll('.marker[href="#' + ask.id + '"]')) {
    link.querySelector("small")?.remove();
    if (value) {
      const label = document.createElement("small");
      label.textContent = "草稿 · " + value;
      link.append(label);
    }
  }
}
for (const choice of document.querySelectorAll(".choice")) {
  choice.addEventListener("change", () => showDraft(choice.closest(".ask"), choice.value));
}
for (const clear of document.querySelectorAll(".clear")) {
  clear.addEventListener("click", () => {
    for (const option of clear.closest(".ask").querySelectorAll(".choice")) option.checked = false;
    showDraft(clear.closest(".ask"), "");
    output.hidden = true;
  });
}
document.getElementById("collect").addEventListener("click", () => {
  const lines = [document.querySelector("h1").textContent + " · 评审意见"];
  for (const module of document.querySelectorAll(".module")) {
    const comments = [];
    for (const ask of module.querySelectorAll(".ask")) {
      const checked = ask.querySelector(".choice:checked");
      const label = checked ? checked.closest("label").textContent.trim() : "待定";
      comments.push(ask.querySelector("h3").textContent + "　" + label);
    }
    const note = module.querySelector(".feedback")?.value.trim();
    if (note) comments.push(note);
    if (comments.length) lines.push("", module.querySelector("h2").textContent, ...comments);
  }
  const general = document.getElementById("note").value.trim();
  if (general) lines.push("", general);
  if (lines.length === 1) lines.push("暂未填写意见。");
  result.value = lines.join("\n");
  message.textContent = "尚未发送";
  output.hidden = false;
  output.scrollIntoView({block:"nearest"});
});
document.getElementById("copy").addEventListener("click", async () => {
  result.select();
  try {
    await navigator.clipboard.writeText(result.value);
    message.textContent = "已复制，请粘贴到对话中。";
  } catch {
    message.textContent = "文字已选中，请使用系统复制。";
  }
});
