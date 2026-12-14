"use client";

import { useCallback, useEffect, useState } from "react";

import { DEMO, DemoReadOnlyError, demoPath } from "@/lib/demo";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function parse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = body.detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return (await res.json()) as T;
}

export async function getJson<T>(path: string): Promise<T> {
  if (DEMO) {
    const file = demoPath(path);
    if (!file) throw new ApiError(404, "Not available in the public demo.");
    return parse<T>(await fetch(file));
  }
  return parse<T>(await fetch(path, { cache: "no-store" }));
}

export async function postJson<T>(path: string, body?: unknown): Promise<T> {
  if (DEMO) {
    if (path === "/api/ask") {
      const answers = await parse<Record<string, T>>(await fetch("/demo/ask.json"));
      const q = (body as { question?: string } | undefined)?.question ?? "";
      const hit = answers[q];
      if (!hit) throw new Error("The public demo answers the example questions only. Live questions run on a local installation.");
      return hit;
    }
    throw new DemoReadOnlyError();
  }
  return parse<T>(
    await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  );
}

/** Fetch JSON on mount (and on `reload()`); keeps the last good data while reloading.
 *  `loading` is derived (the latest request has not answered yet), not set in an effect. */
export function useApi<T>(path: string | null) {
  const [tick, setTick] = useState(0);
  const key = path === null ? null : `${path}#${tick}`;
  const [result, setResult] = useState<{ key: string | null; data: T | null; error: Error | null }>({
    key: null,
    data: null,
    error: null,
  });

  useEffect(() => {
    if (path === null || key === null) return;
    let alive = true;
    getJson<T>(path)
      .then((d) => alive && setResult({ key, data: d, error: null }))
      .catch((e: Error) => alive && setResult((r) => ({ key, data: r.data, error: e })));
    return () => {
      alive = false;
    };
  }, [path, key]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const setData = useCallback((d: T | null) => setResult((r) => ({ ...r, data: d })), []);
  return {
    data: result.data,
    error: result.error,
    loading: key !== null && result.key !== key,
    reload,
    setData,
  };
}
