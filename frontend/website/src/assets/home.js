// The night comparison: two blocks of flats, one window per donor on the hospital's list.
(function () {
  const CALLS_PER_SECOND = 10; // backend default, twilio_calls_per_second
  const FLOORS = 5;
  const byId = (id) => document.getElementById(id);
  const donors = byId("donors");
  const minutes = byId("minutes");

  function shape(name, attributes) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", name);
    Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, value));
    return node;
  }

  // A lit window is a donor whose phone is ringing.
  function drawFlats(svg, count, lit, wall) {
    const columns = Math.ceil(count / FLOORS); // a longer list makes a wider building, never a taller one
    const width = columns * 38 + 10;
    svg.setAttribute("viewBox", "0 -44 420 292");
    const parts = [
      shape("rect", { x: width - 36, y: -34, width: 32, height: 34, rx: 4, fill: "#07332f" }),
      shape("rect", { x: 10, y: 0, width, height: 248, fill: wall }),
      shape("rect", { x: 2, y: -4, width: width + 16, height: 10, fill: "#fffdf8" }),
    ];
    for (let i = 0; i < count; i += 1) {
      const x = 21 + (i % columns) * 38;
      const y = 20 + Math.floor(i / columns) * 45;
      const on = i < lit;
      parts.push(shape("rect", { x, y, width: 26, height: 32, fill: on ? "#ffe07a" : "#0a3d39" }));
      if (on) {
        parts.push(shape("circle", { cx: x + 13, cy: y + 15, r: 5.5, fill: "#12302d" }));
        parts.push(shape("path", { d: `M${x + 3} ${y + 32}q0-10 10-10t10 10z`, fill: "#c8202f" }));
      }
    }
    svg.replaceChildren(...parts);
  }

  function duration(total) {
    if (total < 60) return `${total} min`;
    const rest = total % 60;
    return rest ? `${Math.floor(total / 60)} h ${rest} min` : `${total / 60} h`;
  }

  function update() {
    const count = Number(donors.value);
    const length = Number(minutes.value);
    const seconds = Math.ceil(count / CALLS_PER_SECOND);
    byId("donors-out").textContent = count;
    byId("minutes-out").textContent = length;
    byId("by-hand").textContent = duration(count * length);
    byId("by-haemnet").textContent = `${seconds} sec`;
    byId("together-note").textContent = `All ${count} phones ring`;
    drawFlats(byId("one-caller"), count, 1, "#2f7f77");
    drawFlats(byId("together"), count, count, "#5b9bd9");
  }

  byId("estimate").addEventListener("submit", (event) => event.preventDefault());
  byId("estimate").addEventListener("input", update);
  update();
})();
