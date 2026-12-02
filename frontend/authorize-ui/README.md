# authorize-ui

React (Vite + TypeScript) client-ID page served by the MCP service at `GET /authorize`.

- Build: `npm ci && npm run build` (`npm run dev` for a local dev server).
- Output: `internal/transport/mcp/static/authorize/authorize.js` + `authorize.css` — fixed
  filenames, no content hashes, because the Python middleware whitelists exactly those two
  and serves them from `/authorize-assets/`. The built files are committed.
- Strict CSP: no inline styles/scripts, no external fonts or CDNs, no network calls.
