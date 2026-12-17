# Windy UI (shadcn)

Next.js + [shadcn/ui](https://ui.shadcn.com) control shell. Hiện có **Teleport NPC**.

## Chạy

Từ root repo:

```bat
run_ui.bat
```

Hoặc 2 terminal:

```bat
python api_server.py
cd ui && npm run dev
```

Mở http://127.0.0.1:3000

## Ghi chú

- Ref clone: `_ref/shadcn-ui` (github.com/shadcn-ui/ui)
- API local: `api_server.py` → port **8787**
- Next rewrite `/api/*` → API
