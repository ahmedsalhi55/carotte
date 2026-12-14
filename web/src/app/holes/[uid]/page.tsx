"use client";

import { useParams } from "next/navigation";

import { HoleView } from "@/components/HoleView";

export default function HolePage() {
  const { uid } = useParams<{ uid: string }>();
  return <HoleView key={uid} uid={uid} />;
}
