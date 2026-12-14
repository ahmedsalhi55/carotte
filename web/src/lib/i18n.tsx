"use client";

import { createContext, useCallback, useContext, useEffect, type ReactNode } from "react";

import { useStored } from "@/lib/useStored";

export type Lang = "en" | "fr";

const STRINGS = {
  en: {
    "nav.map": "Map",
    "nav.holes": "Holes",
    "nav.review": "Review",
    "nav.documents": "Reports",
    "nav.operations": "Operations",
    "nav.evaluation": "Evaluation",
    "nav.export": "Export",
    "nav.ask": "Ask",
    tagline: "Drill-hole tables from historical exploration reports, with the evidence for every value.",
    independent: "Independent project, not affiliated with any mining company.",
    "map.title": "Val-d'Or – Bourlamaque",
    "map.sigeom": "SIGÉOM drill holes",
    "map.extracted": "Extracted holes",
    "map.geology": "Regional geology (SIGÉOM WMS)",
    "map.aoi": "Area of interest",
    "map.matched": "Matched to SIGÉOM",
    "map.unmatched": "No SIGÉOM match",
    "map.review": "Needs review",
    "map.open": "Open hole",
    "map.pick": "Select an extracted hole on the map.",
    "hole.collar": "Collar",
    "hole.checks": "Checks against SIGÉOM",
    "hole.lithology": "Lithology",
    "hole.assays": "Assays",
    "hole.surveys": "Survey",
    "hole.evidence": "Evidence",
    "hole.noBox": "This row was not located in the page's text layer. Find it with the printed text below.",
    "hole.unitMissing": "No depth unit is printed for this hole. Depths stay empty until a reviewer sets it.",
    "hole.unitProposed": "Depth unit chosen from the SIGÉOM hole length, not printed in the report. Confirm it.",
    "hole.setUnit": "Set depth unit",
    "hole.source": "Source page",
    "review.approve": "Approve",
    "review.reject": "Reject",
    "review.edit": "Edit",
    "review.undo": "Clear review",
    "review.who": "Reviewer name",
    "review.queue": "Rows with an error or warning that nobody has reviewed yet, most severe first.",
    "export.title": "Export",
    "ops.title": "Operations",
    "eval.title": "Evaluation",
    loading: "Loading…",
    "error.api": "The Carotte API is not reachable. Start it with: uv run uvicorn carotte.api.app:app",
  },
  fr: {
    "nav.map": "Carte",
    "nav.holes": "Sondages",
    "nav.review": "Révision",
    "nav.documents": "Rapports",
    "nav.operations": "Opérations",
    "nav.evaluation": "Évaluation",
    "nav.export": "Exporter",
    "nav.ask": "Questions",
    tagline: "Tables de sondages tirées de rapports d'exploration historiques, avec la preuve de chaque valeur.",
    independent: "Projet indépendant, sans lien avec une société minière.",
    "map.title": "Val-d'Or – Bourlamaque",
    "map.sigeom": "Sondages SIGÉOM",
    "map.extracted": "Sondages extraits",
    "map.geology": "Géologie régionale (WMS SIGÉOM)",
    "map.aoi": "Zone d'intérêt",
    "map.matched": "Apparié à SIGÉOM",
    "map.unmatched": "Sans correspondance SIGÉOM",
    "map.review": "À réviser",
    "map.open": "Ouvrir le sondage",
    "map.pick": "Choisissez un sondage extrait sur la carte.",
    "hole.collar": "Collet",
    "hole.checks": "Contrôles avec SIGÉOM",
    "hole.lithology": "Lithologie",
    "hole.assays": "Analyses",
    "hole.surveys": "Levés de déviation",
    "hole.evidence": "Preuve",
    "hole.noBox":
      "Cette ligne n'a pas été repérée dans la couche texte de la page. Retrouvez-la avec le texte imprimé ci-dessous.",
    "hole.unitMissing":
      "Aucune unité de profondeur n'est imprimée pour ce sondage. Les profondeurs restent vides jusqu'à ce qu'un réviseur la fixe.",
    "hole.unitProposed":
      "Unité de profondeur choisie d'après la longueur SIGÉOM, non imprimée dans le rapport. À confirmer.",
    "hole.setUnit": "Fixer l'unité",
    "hole.source": "Page source",
    "review.approve": "Approuver",
    "review.reject": "Rejeter",
    "review.edit": "Modifier",
    "review.undo": "Annuler la révision",
    "review.who": "Nom du réviseur",
    "review.queue": "Lignes avec une erreur ou un avertissement encore non révisées, les plus graves d'abord.",
    "export.title": "Exporter",
    "ops.title": "Opérations",
    "eval.title": "Évaluation",
    loading: "Chargement…",
    "error.api": "L'API Carotte est injoignable. Démarrez-la avec : uv run uvicorn carotte.api.app:app",
  },
} as const;

export type StringKey = keyof (typeof STRINGS)["en"];

interface Ctx {
  lang: Lang;
  setLang: (l: Lang) => void;
  t: (k: StringKey) => string;
}

const I18n = createContext<Ctx>({ lang: "en", setLang: () => {}, t: (k) => STRINGS.en[k] });

export function I18nProvider({ children }: { children: ReactNode }) {
  const [stored, setStored] = useStored("carotte.lang", "en");
  const lang: Lang = stored === "fr" ? "fr" : "en";
  useEffect(() => {
    document.documentElement.lang = lang; // syncing an external system: allowed in an effect
  }, [lang]);
  const setLang = useCallback((l: Lang) => setStored(l), [setStored]);
  const t = useCallback((k: StringKey) => STRINGS[lang][k], [lang]);
  return <I18n.Provider value={{ lang, setLang, t }}>{children}</I18n.Provider>;
}

export function useI18n() {
  return useContext(I18n);
}
