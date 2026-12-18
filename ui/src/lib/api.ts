const API = process.env.NEXT_PUBLIC_API_URL ?? "";

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = j.detail || JSON.stringify(j);
    } catch {
      /* ignore */
    }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.json() as Promise<T>;
}

export type Account = { title: string; link: string; group: string };

export type NpcRow = {
  map: string;
  x: number;
  y: number;
  npc: string;
  has_click: boolean;
};

export type GameStatus = {
  connected: boolean;
  title?: string;
  hwnd?: number;
  pid?: number;
  map_id?: number;
  x?: number;
  y?: number;
  error?: string;
};

export type CuaBotState = {
  status: "idle" | "running" | "stopping" | "done" | "error";
  running: boolean;
  cycles: number;
  last_total: number;
  error: string;
  log: string[];
};

export type CuaScan = GameStatus & { bot: CuaBotState };

export type ThaiBotState = {
  status: "idle" | "running" | "stopping" | "done" | "error";
  running: boolean;
  cycles: number;
  loops: number;
  errors: number;
  state: string;
  last_total: number;
  error: string;
  log: string[];
};

export type ThaiScan = GameStatus & { bot: ThaiBotState };

export type VoHanState = {
  status: "idle" | "running" | "error";
  running: boolean;
  addr: string | null;
  value: number | null;
  rewrites: number;
  error: string;
  log: string[];
};

export type FarmState = {
  running: boolean;
  current_map?: string;
  map_index?: number;
  maps?: string[];
  fights?: number;
  turns_held?: number | null;
  walked?: number;
  forever?: boolean;
  duration_min?: number;
  elapsed_min?: number;
  total_exp?: number;
  exp_per_kill?: number;
  log?: string[];
};

export type FarmMap = { name: string; id: number; fly: boolean; flyable?: boolean; rate?: number; min?: number; max?: number; mon_avg_lv?: number; mon_min_lv?: number; mon_max_lv?: number; spawns?: number };
export type FarmSuggest = { name: string; id: number; avg_lv: number; min_lv?: number; max_lv?: number; spawns?: number; fly: boolean; diff: number };
export type LootMap = { name: string; id: number; weight: number; top_item: string; top_pct: number; item_kinds: number; avg_lv?: number; fly: boolean; too_high: boolean };
export type MaTamRow = { creature: string; heart_count: number; hearts: string[]; sample_heart: string; maps: string[] };

export type ClientInfo = {
  connected: boolean;
  hwnd?: string;
  pid?: number;
  title?: string | null;
  cls?: string;
  level?: number | null;
  map?: string | null;
  map_id?: number;
  x?: number | null;
  y?: number | null;
  fps?: number | null;
  flying?: string | null;
  error?: string;
};

export const api = {
  runDaily: (title: string, selected: string[], dryRun = false) =>
    req<{ results: { quest: string; status: "done" | "error" | "skipped"; detail: string }[] }>("/api/daily/run", {
      method: "POST",
      body: JSON.stringify({ title, selected, dry_run: dryRun }),
    }),
  health: () => req<{ ok: boolean }>("/api/health"),
  windows: () => req<{ windows: { hwnd: number; title: string }[] }>("/api/windows"),
  accounts: () =>
    req<{ accounts: Account[]; groups: string[] }>("/api/accounts"),
  saveAccounts: (accounts: Account[]) =>
    req<{ ok: boolean; count: number }>("/api/accounts", {
      method: "PUT",
      body: JSON.stringify({ accounts }),
    }),
  startAccounts: (rows: Account[]) =>
    req<{ ok: boolean; results: { title: string; ok: boolean; detail: string }[] }>(
      "/api/accounts/start",
      { method: "POST", body: JSON.stringify({ accounts: rows }) }
    ),
  launchTool: (tool: string) =>
    req<{ ok: boolean; detail: string }>("/api/tools/launch", {
      method: "POST",
      body: JSON.stringify({ tool }),
    }),
  npcs: (q = "", map = "") =>
    req<{ npcs: NpcRow[]; maps: string[]; total: number; source: string }>(
      `/api/npcs?q=${encodeURIComponent(q)}&map=${encodeURIComponent(map)}&limit=100`
    ),
  status: (title: string) =>
    req<GameStatus>(`/api/status?title=${encodeURIComponent(title)}`),
  teleNpc: (body: {
    npc: string;
    map?: string;
    title: string;
    force_leave?: boolean;
  }) =>
    req<{ ok: boolean; result: Record<string, unknown> }>("/api/tele/npc", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  cuaScan: (title = "windy") =>
    req<CuaScan>(`/api/cua/scan?title=${encodeURIComponent(title)}`),
  cuaStatus: () => req<CuaBotState>("/api/cua/status"),
  cuaStart: (title = "windy") =>
    req<{ ok: boolean; detail: string }>("/api/cua/start", {
      method: "POST",
      body: JSON.stringify({ title }),
    }),
  cuaStop: () =>
    req<{ ok: boolean; detail: string }>("/api/cua/stop", {
      method: "POST",
    }),
  thaiScan: (title = "windy") =>
    req<ThaiScan>(`/api/thai/scan?title=${encodeURIComponent(title)}`),
  thaiStatus: () => req<ThaiBotState>("/api/thai/status"),
  thaiStart: (title = "windy") =>
    req<{ ok: boolean; detail: string }>("/api/thai/start", {
      method: "POST",
      body: JSON.stringify({ title }),
    }),
  thaiStop: () =>
    req<{ ok: boolean; detail: string }>("/api/thai/stop", {
      method: "POST",
    }),
  vohanStatus: () => req<VoHanState>("/api/vohan/status"),
  vohanStart: (title = "windy", value = 150) =>
    req<{ ok: boolean; detail: string }>("/api/vohan/start", {
      method: "POST",
      body: JSON.stringify({ title, value }),
    }),
  vohanStop: () =>
    req<{ ok: boolean; detail: string }>("/api/vohan/stop", {
      method: "POST",
    }),
  clientInfo: (title = "") =>
    req<ClientInfo>(`/api/client/info?title=${encodeURIComponent(title)}`),
  clientTeleport: (title: string, x: number, y: number) =>
    req<{ ok: boolean; x?: number; y?: number; error?: string }>("/api/client/teleport", {
      method: "POST",
      body: JSON.stringify({ title, x, y }),
    }),
  clientFly: (title: string, fly: boolean) =>
    req<{ ok: boolean; state?: Record<string, unknown>; error?: string }>("/api/client/fly", {
      method: "POST",
      body: JSON.stringify({ title, fly }),
    }),
  clientBugFly: (title: string, fly: boolean) =>
    req<{ ok: boolean; enabled?: boolean; flag?: string; error?: string }>("/api/client/bugfly", {
      method: "POST",
      body: JSON.stringify({ title, fly }),
    }),
  farmStatus: () => req<FarmState>("/api/farm/status"),
  farmMaps: () => req<{ maps: FarmMap[]; fly_maps: string[] }>("/api/farm/maps"),
  farmSuggest: (title = "") =>
    req<{ level: number; maps: FarmSuggest[] }>(`/api/farm/suggest?title=${encodeURIComponent(title)}`),
  farmLoot: (item = "", title = "") =>
    req<{ item: string; level: number; maps: LootMap[] }>(
      `/api/farm/loot?item=${encodeURIComponent(item)}&title=${encodeURIComponent(title)}`
    ),
  farmMatam: (q = "") =>
    req<{ q: string; total: number; rows: MaTamRow[] }>(`/api/farm/matam?q=${encodeURIComponent(q)}`),
  farmStart: (body: { title: string; maps: string[]; duration_min: number; forever: boolean }) =>
    req<{ ok: boolean; detail: string }>("/api/farm/start", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  farmStop: () =>
    req<{ ok: boolean; detail: string }>("/api/farm/stop", {
      method: "POST",
    }),
};
