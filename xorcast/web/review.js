"use strict";

function blockName(entry) {
  return entry.other == null ? String(entry.block) : entry.block + " ⊕ " + entry.other;
}

function drawComparison() {
  const pair = current.comparison;
  const running = current.status === "running";
  const selectable = !!pair && Object.keys(pair.results).length === 2;
  byId("metrics").hidden = !!pair && !running;
  byId("comparison").hidden = !pair || running;
  byId("replay").hidden = !current.repairs.length;
  const reduction = pair?.repair_reduction;
  byId("saving").hidden = reduction == null;
  if (reduction != null) {
    const percent = Math.abs(reduction * 100).toLocaleString("zh-CN", {maximumFractionDigits: 1});
    text("saving", reduction === 0 ? "补发量相同" : "补发" + (reduction > 0 ? "减少 " : "增加 ") + percent + "%");
  }
  byId("reviewTools").hidden = running || (reduction == null && !current.repairs.length);
  if (!pair || running) return;
  const table = byId("comparisonRows");
  table.replaceChildren();
  const rows = [
    ["补发包数", data => data.repairs],
    ["异或包数", data => data.xor_repairs],
    ["发送总包数", data => data.sent],
    ["应用层字节", data => data.total_bytes.toLocaleString()],
    ["全员耗时", data => data.elapsed_ms == null ? "—" : data.elapsed_ms.toFixed(1) + " ms"]
  ];
  if (!pair.ok) rows.unshift(["状态", data => states[data.status]]);
  for (const [title, value] of rows) {
    const row = table.insertRow();
    row.append(element("th", title));
    for (const key of ["baseline", "idnc"]) {
      row.insertCell().textContent = pair.results[key] ? value(pair.results[key]) : "—";
    }
  }
  for (const button of byId("switchRun").querySelectorAll("button")) {
    button.disabled = !selectable;
    button.setAttribute("aria-pressed", button.dataset.strategy === current.config.strategy);
  }
}

async function recordedRun(run, fromArchive) {
  if (pending) return;
  pending = "review";
  controls();
  try {
    const response = await fetch("/api/history/" + encodeURIComponent(run));
    if (!response.ok) throw new Error();
    const record = await response.json();
    if (record.comparison) {
      record.status = record.comparison.status;
      record.reason = record.comparison.reason;
    }
    if (sheet.open) sheet.close();
    browsing = fromArchive;
    render(record);
  } catch {
    if (sheet.open) sheet.close();
    notice("无法读取这次运行的记录");
  } finally {
    pending = "";
    controls();
  }
}

for (const button of byId("switchRun").querySelectorAll("button")) {
  button.onclick = async () => {
    const run = current.comparison.results[button.dataset.strategy].run;
    if (run !== current.run) await recordedRun(run, browsing);
    button.focus({preventScroll: true});
  };
}

byId("history").onclick = async () => {
  const list = byId("archive");
  list.textContent = "读取中…";
  openSheet("archive", "历史记录");
  try {
    const response = await fetch("/api/history");
    if (!response.ok) throw new Error();
    const items = await response.json();
    list.textContent = items.length ? "" : "暂无记录";
    for (const item of items) {
      const button = element("button", scenarioName(item) + " · " + strategies[item.strategy]);
      const stamp = item.run;
      const time = stamp.slice(4,6) + "/" + stamp.slice(6,8) + " " +
        stamp.slice(9,11) + ":" + stamp.slice(11,13) + ":" + stamp.slice(13,15);
      const info = [time, images[item.image], item.count + " 端", states[item.status]];
      button.append(element("small", info.filter(Boolean).join(" · ")));
      button.onclick = () => recordedRun(item.run, true);
      list.append(button);
    }
  } catch {
    list.textContent = "读取失败，请重试";
  }
};

byId("back").onclick = () => {
  browsing = false;
  render(live);
};

let step = 0;
let playback;
function pause() {
  clearInterval(playback);
  playback = null;
  text("play", "播放");
}

function drawStep() {
  const entry = current.repairs[step];
  const last = step === current.repairs.length - 1;
  if (last) pause();
  byId("prev").disabled = step === 0;
  byId("next").disabled = last;
  byId("play").hidden = current.repairs.length === 1;
  if (last) text("play", "重播");
  text("step", (step + 1) + " / " + current.repairs.length);
  text("sequence", "第 " + entry.round + " 轮 · 序号 " + entry.seq);
  text("packet", entry.other == null ? "原块 " + entry.block : blockName(entry));
  const panel = byId("outcome");
  panel.replaceChildren();
  for (const role of members) {
    const needs = entry.expected[role];
    if (needs == null) continue;
    const restored = entry.restored[role];
    const known = needs === entry.block ? entry.other : entry.block;
    const row = element("div", "");
    const before = roles[role] + "缺 " + needs + " 号" + (known == null ? "" : "，已有 " + known + " 号");
    const dropped = current.receivers[role].dropped.includes(entry.seq);
    const after = restored == null ? (dropped ? "模拟丢弃" : "未恢复") : "补回 " + restored + " 号";
    const badge = element("span", after);
    badge.className = restored == null ? "chip missed" : "chip";
    row.append(element("span", before), badge);
    panel.append(row);
  }
}

byId("replay").onclick = () => {
  step = 0;
  pause();
  drawStep();
  openSheet("player", "补发回放");
};
byId("prev").onclick = () => { pause(); step--; drawStep(); };
byId("next").onclick = () => { pause(); step++; drawStep(); };
byId("play").onclick = () => {
  if (playback) return pause();
  if (step === current.repairs.length - 1) {
    step = 0;
    drawStep();
  }
  text("play", "暂停");
  playback = setInterval(() => { step++; drawStep(); }, 1400);
};
sheet.addEventListener("close", pause);
