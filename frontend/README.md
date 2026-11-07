# EchoMind web UI

The browser front end of EchoMind: React 19, TypeScript, Vite 6 and Tailwind CSS 4, with Lucide icons and wavesurfer.js waveforms. See the [project README](../README.md) for what EchoMind does and how to install it.

In normal use you don't run this folder yourself. `scripts\start.bat` (or the **EchoMind** desktop shortcut) serves it with Vite on <http://127.0.0.1:8766> and opens it in your browser. The installer also builds it into `frontend/dist`, which the backend serves on <http://127.0.0.1:8765>.

## Development

```powershell
scripts\dev.ps1          # from the project root: backend on :8765 + Vite with hot reload on http://127.0.0.1:5173
```

Or, with the backend already running:

```powershell
cd frontend
npm run dev              # proxies /api/, /ws, /docs and /openapi.json to ECHOMIND_BACKEND (default http://127.0.0.1:8765)
```

| Command | What it does |
|---|---|
| `npm run dev` | Vite dev server with hot reload |
| `npm run build` | Type check (`tsc -b`), then build into `dist/` |
| `npm run typecheck` | Type check only |
| `npm test` | Unit tests (Vitest + Testing Library, jsdom) |
| `npm run e2e` | Browser tests (Playwright), see below |
| `npm run lint` | ESLint |

## Layout

| Path | Contents |
|---|---|
| `src/pages/` | One page per sidebar section (Text to Speech, Voice Cloning, Dubbing, Agents, …) |
| `src/components/` | App shell, shared UI, toasts, audio player and recorder, consent panel, workflow pieces (file input, voice and language pickers, job progress, results, history) |
| `src/lib/` | API client, hooks, microphone capture, streaming audio playback over WebSocket, shared types |
| `e2e/` | Playwright specs: `smoke`, `workflows`, `consent`, `voice-design` |

## End-to-end tests

The Playwright tests drive a real, running EchoMind with real models:

1. Start the server: `scripts\start.ps1 -NoBrowser` (set `ECHOMIND_URL` to test another address).
2. Install the browser once: `npx playwright install chromium`.
3. The consent tests play synthetic WAV files as a fake microphone. They are not stored in git. Generate them once, from `backend`, with the main venv's interpreter: `python tests\make_e2e_fixtures.py` (needs the Kokoro model).
4. `npm run e2e`

The tests create voices, agents, projects and API keys in the server's database. To keep your own library clean, run the test server with a separate `ECHOMIND_DATA_DIR`.
