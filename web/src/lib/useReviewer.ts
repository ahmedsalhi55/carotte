"use client";

import { useStored } from "@/lib/useStored";

/** The reviewer's name, kept in this browser. Every review action is logged under it. */
export function useReviewer() {
  const [reviewer, setReviewer] = useStored("carotte.reviewer", "");
  return { reviewer, setReviewer };
}
