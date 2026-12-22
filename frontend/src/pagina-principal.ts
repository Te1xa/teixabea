import {
  AuthError,
  authFetch,
  fetchCurrentUser,
  getToken,
  logout,
} from "./auth.js";

interface DatasetMeta {
  id: string;
  name: string;
  sheet: string;
  rows: number;
  columns: string[];
  numeric_columns: string[];
}
interface ImportResult extends DatasetMeta {
  warnings: string[];
}
interface ChartResult {
  labels: string[];
  values: number[];
  rows: number;
}
interface RowsResult {
  columns: string[];
  rows: Record<string, unknown>[];
  total: number;
}
type ChartType = "bar" | "line" | "pie";
type Aggregation = "sum" | "mean" | "count" | "min" | "max";

const AGG_LABEL: Record<Aggregation, string> = {
  sum: "Soma",
  mean: "Média",
  count: "Contagem",
  min: "Mínimo",
  max: "Máximo",
};
const PALETTE = [
  "#b5f08b",
  "#5ed3a0",
  "#4aa8d8",
  "#e6d96a",
  "#e58f6b",
  "#a98be0",
  "#7fd0d0",
  "#d9a0c8",
];
const fmt = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 2 });
// Sem ponto de milhar: na tabela, uma coluna de anos não pode virar 2.024.
const cellFmt = new Intl.NumberFormat("pt-BR", {
  maximumFractionDigits: 10,
  useGrouping: false,
});
const cell = (v: unknown): string =>
  esc(typeof v === "number" ? cellFmt.format(v) : v);

const state = {
  datasets: [] as DatasetMeta[],
  activeId: null as string | null,
  chartType: "bar" as ChartType,
  chart: null as ChartResult | null,
};

function $<T extends HTMLElement>(id: string): T {
  const el = document.getElementById(id);
  if (!el) throw new Error(`Elemento #${id} não encontrado`);
  return el as T;
}
const esc = (s: unknown): string =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ]!,
  );

async function api<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await authFetch(url, init).catch((e: unknown) => {
    if (e instanceof AuthError) throw e;
    throw new Error(
      "Não foi possível conectar ao servidor. Verifique a conexão e tente novamente.",
    );
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(
      typeof body.detail === "string"
        ? body.detail
        : "Algo deu errado. Tente novamente.",
    );
  }
  return res.json() as Promise<T>;
}

let toastTimer: number | undefined;
function toast(message: string, ok = false): void {
  const el = $("toast");
  el.textContent = message;
  el.className = ok ? "toast ok" : "toast";
  el.hidden = false;
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => (el.hidden = true), 4000);
}

function showNotice(
  kind: "error" | "warning",
  title: string,
  messages: string[],
): void {
  $("notice").className = kind === "warning" ? "notice warning" : "notice";
  $("notice-title").textContent = title;
  $("notice-list").innerHTML = messages
    .map((m) => `<li>${esc(m)}</li>`)
    .join("");
  $("notice").hidden = false;
}
const hideNotice = (): void => {
  $("notice").hidden = true;
};

function handleError(e: unknown): void {
  if (e instanceof AuthError) return logout();
  toast((e as Error).message);
}

const active = (): DatasetMeta | undefined =>
  state.datasets.find((d) => d.id === state.activeId);
const options = (items: string[], selected?: string): string =>
  items
    .map(
      (i) =>
        `<option value="${esc(i)}"${i === selected ? " selected" : ""}>${esc(i)}</option>`,
    )
    .join("");

function renderDatasetControls(): void {
  const ds = active();
  const select = $<HTMLSelectElement>("dataset-select");
  select.innerHTML = state.datasets.length
    ? state.datasets
        .map(
          (d) =>
            `<option value="${d.id}"${d.id === state.activeId ? " selected" : ""}>${esc(d.name)}</option>`,
        )
        .join("")
    : `<option>Nenhum conjunto</option>`;

  const cols = ds?.columns ?? [];
  const nums = ds?.numeric_columns ?? [];
  $<HTMLSelectElement>("category-select").innerHTML = options(cols, cols[0]);
  $<HTMLSelectElement>("value-select").innerHTML = options(
    nums,
    nums[nums.length - 1],
  );

  const noData = !ds || nums.length === 0;
  for (const id of [
    "dataset-select",
    "category-select",
    "agg-select",
    "value-select",
  ]) {
    $<HTMLSelectElement>(id).disabled = !ds;
  }
  $<HTMLButtonElement>("generate-btn").disabled = noData;
  $<HTMLButtonElement>("delete-btn").disabled = !ds;

  $("stat-datasets").textContent = String(state.datasets.length);
  $("stat-rows").textContent = String(ds?.rows ?? 0);
  $("stat-numeric").textContent = String(nums.length).padStart(2, "0");
  $("stat-sheet").textContent = ds
    ? `Aba: ${ds.sheet}`
    : "Nenhum conjunto ativo";
  $("active-name").textContent = ds?.name ?? "—";
}

function niceScale(
  min: number,
  max: number,
): { lo: number; hi: number; ticks: number[] } {
  const lo0 = Math.min(0, min);
  const hi0 = Math.max(0, max);
  const span = hi0 - lo0 || 1;
  const raw = span / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const norm = raw / mag;
  const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * mag;
  const lo = Math.floor(lo0 / step) * step;
  const hi = Math.ceil(hi0 / step) * step;
  const ticks: number[] = [];
  for (let v = lo; v <= hi + step / 2; v += step)
    ticks.push(Number(v.toFixed(10)));
  return { lo, hi, ticks };
}

function cartesianSvg(c: ChartResult, type: "bar" | "line"): string {
  const W = 760,
    H = 320,
    L = 52,
    R = 12,
    T = 14,
    B = 34;
  const { lo, hi, ticks } = niceScale(
    Math.min(...c.values),
    Math.max(...c.values),
  );
  const y = (v: number): number => T + (H - T - B) * (1 - (v - lo) / (hi - lo));
  const slot = (W - L - R) / c.labels.length;
  const cx = (i: number): number => L + slot * (i + 0.5);

  const grid = ticks
    .map(
      (t) =>
        `<line class="grid" x1="${L}" x2="${W - R}" ` +
        `y1="${y(t)}" y2="${y(t)}"/>` +
        `<text x="${L - 8}" y="${y(t) + 4}" ` +
        `text-anchor="end">${fmt.format(t)}</text>`,
    )
    .join("");
  const every = Math.ceil(c.labels.length / 12);
  const xLabels = c.labels
    .map((l, i) =>
      i % every
        ? ""
        : `<text x="${cx(i)}" y="${H - 10}" ` +
          `text-anchor="middle">${esc(
            l.length > 12 ? l.slice(0, 11) + "…" : l,
          )}</text>`,
    )
    .join("");

  let marks = "";
  if (type === "bar") {
    const bw = Math.min(slot * 0.55, 56);
    marks = c.values
      .map((v, i) => {
        const top = Math.min(y(v), y(0));
        const height = Math.max(Math.abs(y(v) - y(0)), 1);
        return (
          `<rect class="bar" x="${cx(i) - bw / 2}" y="${top}" ` +
          `width="${bw}" height="${height}" rx="2">` +
          `<title>${esc(c.labels[i])}: ${fmt.format(v)}</title></rect>`
        );
      })
      .join("");
  } else {
    const pts = c.values.map((v, i) => `${cx(i)},${y(v)}`).join(" ");
    marks =
      `<polyline class="line" points="${pts}"/>` +
      c.values
        .map(
          (v, i) =>
            `<circle class="dot" cx="${cx(i)}" cy="${y(v)}" r="4">` +
            `<title>${esc(c.labels[i])}: ${fmt.format(v)}</title></circle>`,
        )
        .join("");
  }
  const chartName = type === "bar" ? "barras" : "linhas";
  return (
    `<svg viewBox="0 0 ${W} ${H}" role="img" ` +
    `aria-label="Gráfico de ${chartName}">${grid}${marks}${xLabels}</svg>`
  );
}

function pieSvg(c: ChartResult): string {
  const pairs = c.labels
    .map((label, i) => ({ label, v: c.values[i] }))
    .filter((p) => p.v > 0);
  const total = pairs.reduce((s, p) => s + p.v, 0);
  if (total <= 0)
    return `<p class="empty">O gráfico de setores precisa de valores positivos.</p>`;

  const R = 120,
    cx = 150,
    cy = 150;
  let angle = -Math.PI / 2;
  const slices = pairs
    .map((p, i) => {
      const color = PALETTE[i % PALETTE.length];
      const title = `<title>${esc(p.label)}: ${fmt.format(p.v)} (${fmt.format((p.v / total) * 100)}%)</title>`;
      if (pairs.length === 1)
        return `<circle cx="${cx}" cy="${cy}" r="${R}" fill="${color}">${title}</circle>`;
      const a0 = angle;
      angle += (p.v / total) * Math.PI * 2;
      const large = angle - a0 > Math.PI ? 1 : 0;
      const pt = (a: number): string =>
        `${cx + R * Math.cos(a)} ${cy + R * Math.sin(a)}`;
      return (
        `<path d="M${cx} ${cy} L${pt(a0)} ` +
        `A${R} ${R} 0 ${large} 1 ${pt(angle)} Z" ` +
        `fill="${color}" stroke="#101a16" stroke-width="2">${title}</path>`
      );
    })
    .join("");
  const legend = pairs
    .slice(0, 12)
    .map(
      (p, i) =>
        `<g transform="translate(0 ${i * 22})">` +
        `<rect width="10" height="10" rx="2" y="-9" ` +
        `fill="${PALETTE[i % PALETTE.length]}"/>` +
        `<text x="18" y="0">${esc(p.label)} · ` +
        `${fmt.format((p.v / total) * 100)}%</text></g>`,
    )
    .join("");
  const legendTop = Math.max(40, 150 - pairs.slice(0, 12).length * 11);
  return (
    `<svg viewBox="0 0 560 300" role="img" ` +
    `aria-label="Gráfico de setores">${slices}` +
    `<g class="legend" transform="translate(330 ${legendTop})">` +
    `${legend}</g></svg>`
  );
}

function renderChart(): void {
  const c = state.chart;
  const host = $("chart");
  if (!c || c.labels.length === 0) {
    const ds = active();
    const message = !ds
      ? "Importe uma planilha Excel para começar."
      : ds.numeric_columns.length === 0
        ? "Esta planilha não tem nenhuma coluna só com números, então não há o que somar no gráfico. Veja o conteúdo na aba “Dados”."
        : "Escolha as colunas e clique em “Gerar gráfico”.";
    host.innerHTML = `<p class="empty">${message}</p>`;
    for (const id of ["chart-title", "chart-count", "chart-foot"])
      $(id).textContent = "";
    $("values-table").innerHTML = "";
    return;
  }
  host.innerHTML =
    state.chartType === "pie" ? pieSvg(c) : cartesianSvg(c, state.chartType);

  const agg = $<HTMLSelectElement>("agg-select").value as Aggregation;
  const cat = $<HTMLSelectElement>("category-select").value;
  const val = $<HTMLSelectElement>("value-select").value;
  $("chart-title").textContent = `${AGG_LABEL[agg]} de ${val} por ${cat}`;
  $("chart-count").textContent = `${c.labels.length} categorias`;
  $("chart-foot").textContent =
    `${c.rows} linhas com categoria · ordem original da planilha`;
  $("values-table").innerHTML =
    `<thead><tr><th>${esc(cat)}</th><th>${esc(val)}</th></tr></thead><tbody>` +
    c.labels
      .map(
        (l, i) =>
          `<tr><td>${esc(l)}</td><td>${fmt.format(c.values[i])}</td></tr>`,
      )
      .join("") +
    `</tbody>`;
}

async function renderData(): Promise<void> {
  const ds = active();
  const table = $("data-table");
  if (!ds) {
    table.innerHTML = "";
    $("data-foot").textContent = "";
    return;
  }
  const data = await api<RowsResult>(`/api/datasets/${ds.id}/rows?limit=200`);
  table.innerHTML =
    `<thead><tr>${data.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>` +
    data.rows
      .map(
        (r) =>
          `<tr>${data.columns.map((c) => `<td>${cell(r[c])}</td>`).join("")}</tr>`,
      )
      .join("") +
    `</tbody>`;
  $("data-foot").textContent =
    `Mostrando ${data.rows.length} de ${data.total} linhas`;
}

async function generateChart(): Promise<void> {
  const ds = active();
  if (!ds || ds.numeric_columns.length === 0) {
    state.chart = null;
    renderChart();
    return;
  }
  try {
    state.chart = await api<ChartResult>(`/api/datasets/${ds.id}/chart`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        category: $<HTMLSelectElement>("category-select").value,
        value: $<HTMLSelectElement>("value-select").value,
        aggregation: $<HTMLSelectElement>("agg-select").value,
      }),
    });
    renderChart();
  } catch (e) {
    handleError(e);
  }
}

async function selectDataset(id: string | null): Promise<void> {
  state.activeId = id;
  state.chart = null;
  renderDatasetControls();
  renderChart();
  await generateChart();
  try {
    await renderData();
  } catch (e) {
    handleError(e);
  }
}

async function loadDatasets(preferId?: string): Promise<void> {
  state.datasets = await api<DatasetMeta[]>("/api/datasets");
  const id =
    state.datasets.find((d) => d.id === (preferId ?? state.activeId))?.id ??
    state.datasets[0]?.id ??
    null;
  await selectDataset(id);
}

async function importFile(file: File): Promise<void> {
  const button = $<HTMLButtonElement>("import-btn");
  const label = button.textContent;
  const form = new FormData();
  form.append("file", file);
  hideNotice();
  button.disabled = true;
  button.textContent = "Importando…";
  try {
    const meta = await api<ImportResult>("/api/datasets", {
      method: "POST",
      body: form,
    });
    await loadDatasets(meta.id);
    toast(`“${meta.name}” importado.`, true);
    if (meta.warnings.length)
      showNotice(
        "warning",
        `“${meta.name}” foi importado, mas confira:`,
        meta.warnings,
      );
  } catch (e) {
    if (e instanceof AuthError) return logout();
    showNotice("error", `Não foi possível importar “${file.name}”.`, [
      (e as Error).message,
    ]);
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

async function deleteActive(): Promise<void> {
  const ds = active();
  if (
    !ds ||
    !window.confirm(
      `Excluir o conjunto “${ds.name}”? Essa ação não pode ser desfeita.`,
    )
  )
    return;
  try {
    await api(`/api/datasets/${ds.id}`, { method: "DELETE" });
    hideNotice();
    state.activeId = null;
    await loadDatasets();
    toast("Conjunto excluído.", true);
  } catch (e) {
    handleError(e);
  }
}

function bind(): void {
  const fileInput = $<HTMLInputElement>("file-input");
  $("import-btn").addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    const file = fileInput.files?.[0];
    if (file) void importFile(file);
    fileInput.value = "";
  });

  $("notice-close").addEventListener("click", hideNotice);

  $("dataset-select").addEventListener("change", (e) => {
    hideNotice();
    void selectDataset((e.target as HTMLSelectElement).value);
  });
  $("generate-btn").addEventListener("click", () => void generateChart());
  $("delete-btn").addEventListener("click", () => void deleteActive());

  document.querySelectorAll<HTMLButtonElement>(".viz").forEach((btn) =>
    btn.addEventListener("click", () => {
      state.chartType = btn.dataset.type as ChartType;
      document.querySelectorAll<HTMLButtonElement>(".viz").forEach((b) => {
        const on = b === btn;
        b.classList.toggle("active", on);
        b.setAttribute("aria-checked", String(on));
      });
      renderChart();
    }),
  );

  document.querySelectorAll<HTMLButtonElement>(".tab").forEach((btn) =>
    btn.addEventListener("click", () => {
      const view = btn.dataset.view;
      document.querySelectorAll<HTMLButtonElement>(".tab").forEach((b) => {
        b.classList.toggle("active", b === btn);
        b.setAttribute("aria-selected", String(b === btn));
      });
      $("chart-view").hidden = view !== "chart";
      $("data-view").hidden = view !== "data";
    }),
  );
}

function renderUser(name: string, role: "admin" | "user"): void {
  $("user-name").textContent = name;
  $("user-avatar").textContent = name.charAt(0).toUpperCase();
  $("user-role").hidden = role !== "admin";
  $("user-box").hidden = false;
  $("logout-btn").addEventListener("click", logout);
}

async function start(): Promise<void> {
  if (!getToken()) return logout();
  try {
    const user = await fetchCurrentUser();
    renderUser(user.name, user.role);
    bind();
    await loadDatasets();
  } catch (e) {
    if (e instanceof AuthError) return logout();
    handleError(e);
  }
}

void start();
