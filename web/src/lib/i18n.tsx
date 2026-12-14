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
    "col.from": "From m",
    "col.to": "To m",
    "col.description": "Description (original)",
    "col.sample": "Sample",
    "col.au": "Au g/t",
    "col.printed": "As printed",
    "col.depth": "Depth m",
    "col.azimuth": "Azimuth",
    "col.dip": "Dip",
    "col.page": "p.",
    "col.hole": "Hole",
    "col.report": "Report",
    "col.year": "Year",
    "col.length": "Length",
    "col.unit": "Depth unit",
    "col.checks": "Checks",
    "col.rows": "Rows",
    "col.reviewed": "Reviewed",
    "col.errors": "Errors",
    "col.warnings": "Warnings",
    "col.model": "Model",
    "collar.en": "Easting / Northing",
    "collar.grid": "Grid in report",
    "review.add": "Add missing row",
    "hole.back": "← Holes",
    "ask.placeholder": "Ask in English or French, e.g. What was the ultimate depth of hole AN-1?",
    "ask.button": "Ask",
    "ask.sub": "Answers come only from the indexed report pages and the extracted tables, with the page for every claim. Check the cited page before relying on an answer.",
    "ask.examples": "Examples from the test set",
    "ask.cited": "The cited page opens here.",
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
    "col.from": "De (m)",
    "col.to": "À (m)",
    "col.description": "Description (originale)",
    "col.sample": "Échantillon",
    "col.au": "Au g/t",
    "col.printed": "Tel qu'imprimé",
    "col.depth": "Profondeur (m)",
    "col.azimuth": "Azimut",
    "col.dip": "Plongée",
    "col.page": "p.",
    "col.hole": "Sondage",
    "col.report": "Rapport",
    "col.year": "Année",
    "col.length": "Longueur",
    "col.unit": "Unité de profondeur",
    "col.checks": "Contrôles",
    "col.rows": "Lignes",
    "col.reviewed": "Révisées",
    "col.errors": "Erreurs",
    "col.warnings": "Avertissements",
    "col.model": "Modèle",
    "collar.en": "Est / Nord",
    "collar.grid": "Grille du rapport",
    "review.add": "Ajouter une ligne manquante",
    "hole.back": "← Sondages",
    "ask.placeholder": "Posez votre question en français ou en anglais, p. ex. Quelle compagnie a foré le trou L-81-4A ?",
    "ask.button": "Demander",
    "ask.sub": "Les réponses viennent uniquement des pages indexées et des tables extraites, avec la page de chaque affirmation. Vérifiez la page citée avant de vous fier à une réponse.",
    "ask.examples": "Exemples tirés du jeu de test",
    "ask.cited": "La page citée s'ouvre ici.",
    loading: "Chargement…",
    "error.api": "L'API Carotte est injoignable. Démarrez-la avec : uv run uvicorn carotte.api.app:app",
  },
} as const;

const HEADERS_FR: Record<string, string> = {
  "Backend": "Moteur",
  "API-equivalent (estimate)": "Équivalent API (estimation)",
  "Avg ms / doc": "ms moy. / doc",
  "Avg s / page": "s moy. / page",
  "Calls": "Appels",
  "Documents": "Documents",
  "Errors": "Erreurs",
  "Failed": "Échecs",
  "Holes": "Sondages",
  "Input tokens": "Jetons en entrée",
  "n": "n",
  "Output tokens": "Jetons en sortie",
  "Pages extracted": "Pages extraites",
  "Pages": "Pages",
  "Seconds": "Secondes",
  "Tables / logs (triage)": "Tableaux / journaux (tri)",
  "Total s": "Total s",
  "Value": "Valeur",
  "Command": "Commande",
  "Contents": "Contenu",
  "File": "Fichier",
  "Flag": "Signalement",
  "Metric": "Mesure",
  "Model": "Modèle",
  "Note": "Note",
  "p.": "p.",
  "Report": "Rapport",
  "Row as printed": "Ligne telle qu'imprimée",
  "Source": "Source",
  "Stage": "Étape",
  "Started": "Début",
  "Status": "Statut",
  "Why": "Motif",
};

export type StringKey = keyof (typeof STRINGS)["en"];

interface Ctx {
  lang: Lang;
  setLang: (l: Lang) => void;
  t: (k: StringKey) => string;
  /** A table header: its French label when French is selected, else the English text. */
  h: (label: string) => string;
}

const I18n = createContext<Ctx>({ lang: "en", setLang: () => {}, t: (k) => STRINGS.en[k], h: (l) => l });

export function I18nProvider({ children }: { children: ReactNode }) {
  const [stored, setStored] = useStored("carotte.lang", "en");
  const lang: Lang = stored === "fr" ? "fr" : "en";
  useEffect(() => {
    document.documentElement.lang = lang; // syncing an external system: allowed in an effect
  }, [lang]);
  const setLang = useCallback((l: Lang) => setStored(l), [setStored]);
  const t = useCallback((k: StringKey) => STRINGS[lang][k], [lang]);
  const h = useCallback((label: string) => (lang === "fr" ? (HEADERS_FR[label] ?? label) : label), [lang]);
  return <I18n.Provider value={{ lang, setLang, t, h }}>{children}</I18n.Provider>;
}

export function useI18n() {
  return useContext(I18n);
}
