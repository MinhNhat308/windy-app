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
};
