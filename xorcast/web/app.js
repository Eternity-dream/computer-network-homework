"use strict";

const byId = id => document.getElementById(id);
const text = (id, value) => { byId(id).textContent = value; };
const images = {alpine: "山湖日落", spectrum: "彩色校准图"};
const roles = {S: "发送端", A: "接收端甲", B: "接收端乙", C: "接收端丙"};
const strategies = {baseline:"普通重传", idnc:"IDNC", compare:"成对对照"};
const states = {running: "传输中", success: "校验通过", failed: "传输失败", cancelled: "已取消"};
let members = ["A", "B"];
const form = byId("settings");
const sheet = byId("sheet");
const cards = {};
let current = {status: "idle"};
let live = null;
let browsing = false;
let image = "alpine";
let snapshot = false;
let online = false;
let pending = "";
let timer;
let revision = 0;

function element(tag, content) {
  const item = document.createElement(tag);
  item.textContent = content;
  return item;
}

function values(list, data) {
  list.replaceChildren();
  for (const [name, value] of Object.entries(data)) {
    if (value == null) continue;
    const item = document.createElement("div");
    item.append(element("dt", name), element("dd", value));
    list.append(item);
  }
}

function picture(img, url) {
  if (url && img.getAttribute("src") !== url) img.src = url;
  img.hidden = !url;
}

for (const role of ["A", "B", "C"]) {
  const card = byId("node").content.firstElementChild.cloneNode(true);
  card.querySelector("h3").textContent = roles[role];
  card.querySelector("img").alt = roles[role] + "重建图";
  card.querySelector("progress").setAttribute("aria-label", roles[role]);
  cards[role] = card;
}

function drawCard(role) {
  const card = cards[role];
  const stats = current.receivers[role];
  const known = snapshot ? stats.reports[0].known : 64 - stats.missing.length;
  const file = role + (snapshot ? "-0.png" : ".png");
  picture(card.querySelector("img"), current.previews[file]);
  card.querySelector(".known").textContent = known + " / 64 块";
  card.querySelector("progress").value = known;
  values(card.querySelector("dl"), snapshot ? {
    "实收": stats.initial_arrivals + " 包",
    "模拟丢弃": stats.initial_drops + " 包",
    "缺失": 64 - known + " 块"
  } : {
    "实收": stats.arrivals + " 包",
    "模拟丢弃": stats.dropped.length + " 包",
    "补回": stats.recovered.length + " 块"
  });
}

function drawMatrix() {
  const picker = byId("round");
  const count = Math.max(...members.map(r => current.receivers[r].reports.length));
  byId("feedback").hidden = !count;
  byId("roundBox").hidden = count < 2;
  if (!count) return;
  if (picker.options.length !== count) {
    const previous = picker.selectedIndex;
    picker.replaceChildren();
    for (let i = 0; i < count; i++) picker.add(new Option(i ? "补发第 " + i + " 轮" : "首轮", i));
    picker.selectedIndex = previous >= 0 && previous < count ? previous : 0;
  }
  if (current.status === "running" && !byId("feedback").open) return;
  const matrix = byId("matrix");
  matrix.replaceChildren();
  for (const role of members) {
    const report = current.receivers[role].reports[picker.selectedIndex];
    if (!report) continue;
    const cells = element("div", "");
    cells.className = "cells";
    const missing = [];
    for (let i = 0; i < 64; i++) {
      const cell = document.createElement("i");
      const start = 2 * Math.floor(i / 8);
      const byte = parseInt(report.bitmap.slice(start, start + 2), 16);
      if (byte & (1 << (i % 8))) {
        missing.push(i);
        cell.className = "missing";
      }
      cell.title = i + " 号" + (cell.className ? "缺失" : "已有");
      cells.append(cell);
    }
    const line = element("div", roles[role]);
    line.className = "feedback-row";
    const blocks = missing.length === 64 ? "0–63" : missing.join(", ");
    line.append(element("span", missing.length ? "缺 " + blocks + " 号" : "已收齐"));
    matrix.append(line, cells);
  }
}

function drawLog() {
  byId("repairs").hidden = !current.repairs.length;
  if (current.status === "running" && !byId("repairs").open) return;
  const log = byId("log");
  log.replaceChildren();
  const labels = ids => ids.map(id => roles[id].at(-1)).join("、") || "—";
  for (const entry of current.repairs) {
    const row = log.insertRow();
    for (const value of [entry.round, entry.seq, blockName(entry), labels(entry.targets), labels(entry.actual)]) {
      row.insertCell().textContent = value;
    }
  }
}

function showPreview(first) {
  snapshot = first;
  byId("first").setAttribute("aria-pressed", first);
  byId("latest").setAttribute("aria-pressed", !first);
  for (const role of members) drawCard(role);
}

function drawDetails() {
  const panel = byId("session");
  const net = current.network;
  function section(title, data) {
    const list = document.createElement("dl");
    values(list, data);
    panel.append(element("h3", title), list);
  }
  panel.replaceChildren();
  section("传输统计", {
    "策略": strategies[current.config.strategy],
    "原块补发": current.original_repairs + " 包",
    "异或补发": current.xor_repairs + " 包",
    "补发轮次": current.rounds,
    "组播数据": current.udp_bytes.toLocaleString() + " B",
    "控制消息": current.control_bytes.toLocaleString() + " B",
    "应用层合计": current.total_bytes.toLocaleString() + " B"
  });
  for (const [role, name] of Object.entries(roles)) {
    const proc = current.processes[role];
    if (!proc?.pid) continue;
    const digest = role === "S" ? current.digest : current.receivers[role].reports.at(-1)?.digest;
    const phase = proc.finished ? "已完成" : current.status === "running" ? (proc.ready ? "已就绪" : "启动中") : "已退出";
    section(name, {"进程号": proc.pid, "状态": phase, "SHA-256": digest});
  }
  section("会话", {"编号": current.run, "组播接口": net.interface, "UDP": net.group + ":" + net.port, "TCP": "127.0.0.1:" + net.tcp});
}

function openSheet(panel, title) {
  text("sheetTitle", title);
  for (const id of ["images", "session", "confirm", "archive", "player", "experiments"]) byId(id).hidden = id !== panel;
  byId("close").hidden = panel === "confirm";
  if (!sheet.open) sheet.showModal();
  else byId("close").focus();
  sheet.scrollTop = 0;
  if (panel === "confirm") byId("cancel").focus();
}

function confirmAction(name) {
  const exiting = name === "exit";
  const active = current.status === "running";
  const title = exiting ? (active ? "中止传输并退出服务？" : "退出本地服务？") : "停止本次传输？";
  text("accept", exiting ? "退出" : "停止");
  byId("accept").onclick = () => {
    sheet.close();
    action(name);
  };
  openSheet("confirm", title);
}

function chooseImage(name) {
  image = name;
  picture(byId("image"), "/" + name + ".png");
  text("imageName", images[name]);
  byId("image").alt = images[name];
  for (const option of byId("images").children) option.setAttribute("aria-pressed", option.dataset.image === name);
}

const scenarios = [...byId("scenario").options];
function setReceivers(count, scenario) {
  form.elements.receivers.value = count;
  const options = scenarios.filter(o => o.dataset.count === "all" || (o.dataset.count || "2") === String(count));
  byId("scenario").replaceChildren(...options);
  byId("scenario").value = options.some(o => o.value === scenario) ? scenario : options[0].value;
  showOptions();
}

function scenarioName(config) {
  if (config.scenario === "overlap") return "共同缺 " + config.k + " 块";
  if (config.scenario === "random") return "随机丢包 " + Math.round(config.rate * 100) + "%";
  const option = scenarios.find(o => o.value === config.scenario);
  return option?.textContent.split(" · ")[0] || config.scenario;
}

function showOptions() {
  const scenario = byId("scenario").value;
  for (const id of ["k", "rate", "seed"]) {
    const field = byId(id);
    field.disabled = scenario !== (id === "k" ? "overlap" : "random");
    field.closest(".field").hidden = field.disabled;
  }
}

function validate(field) {
  const valid = field.disabled || (field.validity.valid && Number.isSafeInteger(field.valueAsNumber));
  const error = byId(field.id + "-error");
  error.hidden = valid;
  field.setAttribute("aria-invalid", !valid);
  if (!valid) error.textContent = field.id === "rate" ? "请输入 0 到 100 之间的整数" : "请输入有效的整数种子";
  return valid;
}

function settings() {
  return {
    image, scenario: byId("scenario").value,
    receivers: Number(form.elements.receivers.value),
    strategy: form.elements.strategy.value,
    interval: Number(form.elements.interval.value),
    k: Number(byId("k").value),
    rate: byId("rate").disabled ? 0.15 : byId("rate").valueAsNumber / 100,
    seed: byId("seed").disabled ? 42 : byId("seed").valueAsNumber
  };
}

function notice(message) {
  text("notice", message);
  byId("notice").hidden = !message;
}

function controls() {
  const running = current.status === "running";
  const locked = !online || !!pending;
  for (const id of ["start", "stop", "reset", "exit"]) byId(id).disabled = locked;
  byId("history").disabled = locked || running;
  byId("exit").hidden = browsing;
  byId("back").hidden = !browsing;
  byId("reset").hidden = browsing || running || !current.run;
  byId("start").hidden = browsing || running;
  byId("stop").hidden = !running;
  const compare = form.elements.strategy.value === "compare";
  const action = (current.run ? "再次" : "开始") + (compare ? "对照" : "传输");
  text("startLabel", pending === "start" ? "启动中" : action);
}

function render(result) {
  const changed = current.run !== result.run;
  const finished = current.status === "running" && result.status !== "running";
  current = result;
  if ((changed || finished) && sheet.open && !byId("confirm").hidden) sheet.close();
  byId("settings").hidden = !!result.run;
  byId("results").hidden = !result.run;
  byId("state").hidden = !result.run;
  text("state", (browsing ? "历史 · " : "") + (states[result.status] || ""));
  byId("state").dataset.status = result.status;
  notice(result.status === "failed" ? result.reason : "");
  controls();
  if (changed) {
    snapshot = false;
    byId("feedback").open = false;
    byId("repairs").open = false;
    for (const id of ["round", "matrix", "log", "session"]) byId(id).replaceChildren();
    if (sheet.open) sheet.close();
    document.querySelector("h1").focus({preventScroll:true});
    window.scrollTo(0, 0);
  }
  if (!result.run) return;
  const config = result.config;
  if (changed) {
    members = config.members;
    byId("nodes").replaceChildren(...members.map(role => cards[role]));
  }
  if (!browsing && changed) {
    chooseImage(config.image);
    setReceivers(config.members.length, config.scenario);
    form.elements.strategy.value = result.comparison ? "compare" : config.strategy;
    byId("k").value = config.k ?? 4;
    byId("rate").value = Math.round((config.rate ?? 0.15) * 100);
    byId("seed").value = config.seed;
    form.elements.interval.value = config.timing.interval * 1000;
    controls();
  }
  text("preset", scenarioName(config));
  const active = result.comparison && result.status !== "running" ? "" : strategies[config.strategy];
  text("selection", [images[config.image], config.timing.interval * 1000 + " ms", active].filter(Boolean).join(" · "));
  picture(byId("source"), result.previews["S.png"] || (images[config.image] && "/" + config.image + ".png"));
  values(byId("metrics"), {
    "发送总量": result.sent + " 包", "补发": result.repairs.length + " 包",
    "全员耗时": result.elapsed_ms == null ? null : result.elapsed_ms.toFixed(1) + " ms"
  });
  drawComparison();
  byId("views").hidden = !result.repairs.length || !members.every(role =>
    result.previews[role + "-0.png"] && result.receivers[role].reports[0]);
  showPreview(snapshot);
  drawMatrix();
  drawLog();
  if (sheet.open && !byId("session").hidden) drawDetails();
}

async function refresh() {
  const version = revision;
  try {
    const response = await fetch("/api/state");
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (version !== revision) return;
    const update = !online || live?.run !== result.run || live?.status !== result.status || result.status === "running";
    online = true;
    live = result;
    if (update && !browsing) render(result);
    else controls();
  } catch {
    if (version !== revision) return;
    online = false;
    controls();
    notice("连接已断开，正在重连…");
  }
  timer = setTimeout(refresh, current.status === "running" ? 120 : 1500);
}

async function action(name, params = {}) {
  if (pending || !online) return;
  clearTimeout(timer);
  revision++;
  pending = name;
  controls();
  try {
    const response = await fetch("/api/" + name, {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(params)
    });
    const result = await response.json();
    if (!response.ok) {
      notice(result.error);
      byId("notice").focus();
    } else if (name === "exit") {
      online = false;
      byId("settings").hidden = byId("results").hidden = byId("exit").hidden = byId("history").hidden = true;
      document.querySelector(".actions").hidden = byId("notice").hidden = true;
      byId("state").hidden = false;
      text("state", "已退出");
      return;
    }
  } catch {
    notice("操作未完成，请重试");
  }
  pending = "";
  refresh();
}

byId("round").onchange = drawMatrix;
byId("feedback").ontoggle = () => { if (current.run) drawMatrix(); };
byId("repairs").ontoggle = () => { if (current.run) drawLog(); };
byId("latest").onclick = () => showPreview(false);
byId("first").onclick = () => showPreview(true);
byId("details").onclick = () => {
  drawDetails();
  openSheet("session", "会话详情");
};
byId("change").onclick = () => openSheet("images", "选择图像");
for (const option of byId("images").children) {
  option.onclick = () => {
    chooseImage(option.dataset.image);
    sheet.close();
  };
}
for (const id of ["close","cancel"]) byId(id).onclick = () => sheet.close();
for (const id of ["stop","exit"]) byId(id).onclick = () => confirmAction(id);
byId("reset").onclick = () => action("reset");
byId("scenario").onchange = showOptions;
for (const field of form.elements.receivers) field.onchange = () => setReceivers(field.value, byId("scenario").value);
for (const field of form.elements.strategy) field.onchange = controls;
for (let k = 0; k <= 8; k++) byId("k").add(new Option(k + " 块", k, false, k === 4));
const fields = [byId("rate"), byId("seed")];
for (const field of fields) {
  field.onblur = () => validate(field);
  field.oninput = () => { if (field.getAttribute("aria-invalid") === "true") validate(field); };
}
form.onsubmit = event => {
  event.preventDefault();
  const invalid = fields.filter(field => !validate(field));
  if (invalid.length) invalid[0].focus();
  else action("start", settings());
};
chooseImage(image);
setReceivers(2, "complement");
document.addEventListener("DOMContentLoaded", () => refresh());
