# Website

React + Vite + Tailwind (plain JS). Two pages: input (`/`) and results (`/jobs/:id`).
Talks only to the job store API (`src/lib/api.js`); never calls agents directly.

Owner: Frontend + demo lead.

## Run

```bash
npm install
npm run dev
```

It runs on a built-in mock job by default, so it works before the backend exists.
Preview the error states with `/jobs/demo?mock=fail-agent` or `/jobs/demo?mock=fail-tts`.
To use the real job store, run it on port 8000 and start with `VITE_USE_MOCK=false npm run dev`.
`/api/*` is proxied to `JOBSTORE_URL` (default `http://localhost:8000`).

## Where things are

- `src/pages/InputPage.jsx`: URL fields, length and audience toggles, POST /jobs
- `src/pages/ResultsPage.jsx`: live agent view, script with verdict badges, source panel, scores, audio, credits
- `src/lib/mock.js`: the fake job. Fields marked ASSUMED aren't in the design doc yet
- `src/index.css`: coffee shop palette and the few custom effects

## Opening animation

`src/intro/`: a pen-sketch gift box that pops open into a snow globe, played once per
browser session (skip with the button or any key; off for reduced motion; `/?intro` replays it).
The model is built by `blender/build_scene.py` (Blender 5.3 or `pip install bpy`) and exported to
`public/present.glb`: `python blender/build_scene.py public/present.glb`.
