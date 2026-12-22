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
