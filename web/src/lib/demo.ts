// Public read-only demo: the app reads JSON snapshots written by `carotte demo` from /demo/
// instead of calling the API. No scans are included (ADR-006).
export const DEMO = process.env.NEXT_PUBLIC_DEMO === "1";

const STATIC: Record<string, string> = {
  "/api/meta": "/demo/meta.json",
  "/api/summary": "/demo/summary.json",
  "/api/holes": "/demo/holes.json",
  "/api/map/sigeom": "/demo/sigeom.json",
  "/api/documents": "/demo/documents.json",
  "/api/operations": "/demo/operations.json",
  "/api/evaluation": "/demo/evaluation.json",
  "/api/review/queue": "/demo/queue.json",
  "/api/ask/examples": "/demo/ask_examples.json",
};

export function demoPath(path: string): string | null {
  const clean = path.split("?")[0];
  if (STATIC[clean]) return STATIC[clean];
  const hole = /^\/api\/holes\/([^/]+)$/.exec(clean);
  if (hole) return `/demo/holes/${hole[1]}.json`;
  return null;
}

export class DemoReadOnlyError extends Error {
  constructor() {
    super("This is the read-only public demo: reviewing and editing work on a local installation.");
  }
}
