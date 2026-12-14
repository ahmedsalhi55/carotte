"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, type ReactNode } from "react";

import { DEMO } from "@/lib/demo";
import { useI18n, type StringKey } from "@/lib/i18n";

const NAV: { href: string; key: StringKey }[] = [
  { href: "/", key: "nav.map" },
  { href: "/holes", key: "nav.holes" },
  { href: "/review", key: "nav.review" },
  { href: "/ask", key: "nav.ask" },
  { href: "/documents", key: "nav.documents" },
  { href: "/operations", key: "nav.operations" },
  { href: "/evaluation", key: "nav.evaluation" },
  { href: "/export", key: "nav.export" },
];

/** A short length of drill core: the product's mark. */
export function CoreMark({ size = 22 }: { size?: number }) {
  return (
    <svg width={size * 0.5} height={size} viewBox="0 0 10 22" aria-hidden="true">
      <rect x="1" y="0" width="8" height="6" fill="#8a8f94" />
      <rect x="1" y="7" width="8" height="3" fill="#a4471e" />
      <rect x="1" y="11" width="8" height="5" fill="#5f656b" />
      <rect x="1" y="17" width="8" height="5" fill="#b9b2a3" />
    </svg>
  );
}

function NavLinks({ activePath }: { activePath: string | null }) {
  const { t } = useI18n();
  const active = (href: string) =>
    activePath !== null && (href === "/" ? activePath === "/" : activePath.startsWith(href));
  return (
    <nav className="flex flex-col gap-px px-2">
      {NAV.map((n) => (
        <Link
          key={n.href}
          href={n.href}
          className={`rounded-[3px] px-2.5 py-1.5 text-[13.5px] ${
            active(n.href) ? "bg-quartz font-medium text-ink" : "text-ink-2 hover:bg-rule-2 hover:text-ink"
          }`}
        >
          {t(n.key)}
        </Link>
      ))}
    </nav>
  );
}

/** Reads the URL, so it renders inside <Suspense> (Next prerenders the rest of the shell). */
function CurrentNav() {
  return <NavLinks activePath={usePathname()} />;
}

export function Shell({ children }: { children: ReactNode }) {
  const { t, lang, setLang } = useI18n();

  return (
    <div className="flex h-screen min-h-0">
      <aside className="flex w-52 shrink-0 flex-col border-r border-rule bg-panel">
        <Link href="/" className="flex items-center gap-2.5 px-4 pb-3 pt-4">
          <CoreMark />
          <span className="text-[17px] font-semibold tracking-tight">Carotte</span>
        </Link>
        <p className="px-4 pb-4 text-[12px] leading-snug text-ink-3">{t("tagline")}</p>
        <Suspense fallback={<NavLinks activePath={null} />}>
          <CurrentNav />
        </Suspense>
        <div className="mt-auto space-y-3 border-t border-rule px-4 py-3 text-[11px] leading-snug text-ink-3">
          <div className="flex gap-1" role="group" aria-label="Language">
            {(["en", "fr"] as const).map((l) => (
              <button
                key={l}
                onClick={() => setLang(l)}
                className={`rounded-[3px] border px-2 py-0.5 text-[11px] uppercase ${
                  lang === l ? "border-ink bg-ink text-paper" : "border-rule text-ink-2 hover:border-ink-3"
                }`}
              >
                {l}
              </button>
            ))}
          </div>
          <p>
            Contains data from SIGÉOM, Ministère des Ressources naturelles et des Forêts du Québec, published on
            Données Québec under CC-BY 4.0.
          </p>
          <p>{t("independent")}</p>
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-auto">
        {DEMO ? (
          <div className="border-b border-amber/30 bg-amber-soft px-6 py-1.5 text-[12px] text-amber">
            Read-only public demo with precomputed data from public reports. Scans are not included: evidence links open
            the official copies. Reviewing, editing and live questions work on a local installation.
          </div>
        ) : null}
        <Suspense fallback={<div className="p-6 text-[13px] text-ink-3">{t("loading")}</div>}>{children}</Suspense>
      </main>
    </div>
  );
}

export function PageHeader({ title, sub, right }: { title: string; sub?: ReactNode; right?: ReactNode }) {
  return (
    <header className="flex items-end justify-between gap-6 border-b border-rule bg-panel px-6 pb-3 pt-5">
      <div>
        <h1 className="text-[19px] font-semibold tracking-tight">{title}</h1>
        {sub ? <div className="mt-0.5 text-[13px] text-ink-2">{sub}</div> : null}
      </div>
      {right}
    </header>
  );
}

export function ApiState({ error, loading }: { error: Error | null; loading: boolean }) {
  const { t } = useI18n();
  if (error) {
    return (
      <div className="m-6 rounded-[3px] border border-brick/30 bg-brick-soft px-4 py-3 text-[13px] text-brick">
        {error.message.includes("fetch") || error.message.includes("Failed") ? t("error.api") : error.message}
      </div>
    );
  }
  if (loading) return <div className="p-6 text-[13px] text-ink-3">{t("loading")}</div>;
  return null;
}
