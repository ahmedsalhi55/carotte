"use client";

import {
  type GeoJSONSource,
  Map as MLMap,
  NavigationControl,
  Popup,
  ScaleControl,
  setWorkerUrl,
} from "maplibre-gl";
import { useCallback, useEffect, useRef, useState } from "react";

import { DEMO } from "@/lib/demo";
import type { HoleSummary } from "@/lib/types";

// SIGÉOM regional geology, served by the Carotte API from a disk cache: the WMS itself refuses
// browser requests (403 when an Origin header is present). See src/carotte/sources/wms.py.
const GEOLOGY_TILES = DEMO ? "/demo/tiles/{z}/{x}/{y}.png" : "/api/tiles/geology/{z}/{x}/{y}.png";

// The worker file is copied into public/ by scripts/copy-maplibre-worker.mjs.
if (typeof window !== "undefined") setWorkerUrl(`${window.location.origin}/maplibre-gl-worker.mjs`);

export const STATUS_COLOR: Record<HoleSummary["status"], string> = {
  matched: "#2e5e4e",
  unmatched: "#3d5a80",
  needs_review: "#a4471e",
};

interface Props {
  holes: HoleSummary[];
  sigeom: GeoJSON.FeatureCollection | null;
  aoi: GeoJSON.FeatureCollection | null;
  showGeology: boolean;
  selected: string | null;
  onSelect: (uid: string | null) => void;
}

export function HoleMap({ holes, sigeom, aoi, showGeology, selected, onSelect }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<MLMap | null>(null);
  const mounted = useRef(false);
  const [ready, setReady] = useState(false);

  // React (dev mode, and route Activity) runs mount effects twice: mount, cleanup, mount.
  // Removing the map in the first cleanup releases MapLibre's shared worker pool, and the
  // next map then waits forever for workers that were shut down (its style never loads).
  // So removal waits one tick, and an immediate remount keeps the same map.
  const scheduleRemoval = useCallback(() => {
    mounted.current = false;
    const m = map.current;
    setTimeout(() => {
      if (!mounted.current && m && map.current === m) {
        m.remove();
        map.current = null;
        setReady(false);
      }
    }, 0);
  }, []);
  const onSelectRef = useRef(onSelect);
  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    mounted.current = true;
    if (!box.current || map.current) return scheduleRemoval;
    const m = new MLMap({
      container: box.current,
      style: {
        version: 8,
        sources: {
          geology: {
            type: "raster",
            tiles: [`${window.location.origin}${GEOLOGY_TILES}`],
            tileSize: 256,
            minzoom: 8,
            maxzoom: 13,
            attribution: "Géologie: SIGÉOM, MRNF Québec (CC-BY 4.0)",
          },
        },
        layers: [
          { id: "paper", type: "background", paint: { "background-color": "#f6f4ef" } },
          { id: "geology", type: "raster", source: "geology", paint: { "raster-opacity": 0.42, "raster-saturation": -0.25 } },
        ],
      },
      center: [-77.75, 48.1],
      zoom: 10,
      attributionControl: { compact: true },
    });
    m.addControl(new NavigationControl({ showCompass: false }), "top-right");
    m.addControl(new ScaleControl({ unit: "metric" }), "bottom-left");
    m.on("style.load", () => {
      // Fit the AOI (src/carotte/aoi.py) once the container has its final size.
      m.resize();
      m.fitBounds(
        [
          [-77.95, 48.0],
          [-77.55, 48.2],
        ],
        { padding: 24, animate: false },
      );
      setReady(true);
    });
    map.current = m;
    return scheduleRemoval;
  }, [scheduleRemoval]);

  // Data layers.
  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const extracted: GeoJSON.FeatureCollection = {
      type: "FeatureCollection",
      features: holes
        .filter((h) => h.lon !== null && h.lat !== null)
        .map((h) => ({
          type: "Feature",
          geometry: { type: "Point", coordinates: [h.lon as number, h.lat as number] },
          properties: { uid: h.hole_uid, label: h.hole_id, status: h.status },
        })),
    };
    const set = (id: string, data: GeoJSON.FeatureCollection) => {
      const src = m.getSource(id) as GeoJSONSource | undefined;
      if (src) src.setData(data);
      else m.addSource(id, { type: "geojson", data });
    };
    if (aoi) {
      set("aoi", aoi);
      if (!m.getLayer("aoi")) {
        m.addLayer({
          id: "aoi",
          type: "line",
          source: "aoi",
          paint: { "line-color": "#a4471e", "line-width": 1.2, "line-dasharray": [3, 2] },
        });
      }
    }
    if (sigeom) {
      set("sigeom", sigeom);
      if (!m.getLayer("sigeom")) {
        m.addLayer({
          id: "sigeom",
          type: "circle",
          source: "sigeom",
          paint: {
            "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, 1.2, 14, 3.5],
            "circle-color": "#4a5058",
            "circle-opacity": 0.55,
          },
        });
      }
    }
    set("extracted", extracted);
    if (!m.getLayer("extracted")) {
      m.addLayer({
        id: "extracted-halo",
        type: "circle",
        source: "extracted",
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, 7, 14, 12],
          "circle-color": "#ffffff",
          "circle-stroke-color": "#1c1f23",
          "circle-stroke-width": ["case", ["==", ["get", "uid"], selected ?? ""], 2, 0],
        },
      });
      m.addLayer({
        id: "extracted",
        type: "circle",
        source: "extracted",
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 9, 4.5, 14, 8],
          "circle-color": [
            "match",
            ["get", "status"],
            "needs_review",
            STATUS_COLOR.needs_review,
            "unmatched",
            STATUS_COLOR.unmatched,
            STATUS_COLOR.matched,
          ],
        },
      });
      m.on("click", "extracted", (e) => {
        const uid = e.features?.[0]?.properties?.uid as string | undefined;
        onSelectRef.current(uid ?? null);
      });
      const tip = new Popup({ closeButton: false, closeOnClick: false, offset: 10 });
      m.on("mouseenter", "extracted", (e) => {
        m.getCanvas().style.cursor = "pointer";
        const f = e.features?.[0];
        if (!f || f.geometry.type !== "Point") return;
        tip.setLngLat(f.geometry.coordinates as [number, number]).setText(String(f.properties?.label)).addTo(m);
      });
      m.on("mouseleave", "extracted", () => {
        m.getCanvas().style.cursor = "";
        tip.remove();
      });
    }
  }, [ready, holes, sigeom, aoi, selected]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready || !m.getLayer("extracted-halo")) return;
    m.setPaintProperty("extracted-halo", "circle-stroke-width", [
      "case",
      ["==", ["get", "uid"], selected ?? ""],
      2,
      0,
    ]);
  }, [selected, ready]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    m.setLayoutProperty("geology", "visibility", showGeology ? "visible" : "none");
  }, [showGeology, ready]);

  return <div ref={box} className="h-full w-full" />;
}
