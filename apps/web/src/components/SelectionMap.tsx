"use client";

import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import { MapContainer, TileLayer, useMap } from "react-leaflet";
import "@geoman-io/leaflet-geoman-free";
import "leaflet/dist/leaflet.css";
import "@geoman-io/leaflet-geoman-free/dist/leaflet-geoman.css";
import { loadBoundaries } from "@/lib/api";
import { canMapSelection, drawnSelection, mapLayerPolicy, sameView, type MapView } from "@/lib/map-selection";
import { colorFor, gridEdges, mercatorY, valueAtCoordinate, type RasterScale } from "@/lib/raster";
import type { Location, MapRaster } from "@/lib/trend-types";
import type { PanelConfig } from "@/lib/comparison";

type Props = {
  mode: PanelConfig["mode"];
  location: Location | null;
  municipalityLayer: string;
  onSelection: (location: Location | null) => void;
  view: MapView | null;
  onView: (view: MapView) => void;
  raster: MapRaster | null;
  scale: RasterScale;
  readOnly?: boolean;   // shows a selection made elsewhere (panel B following A): no drawing or picking
};

/** Canvas resampled to Web Mercator rows so it lines up with the base map tiles. */
function rasterImage(data: MapRaster, scale: RasterScale): string {
  const { dLat, south, north, west, east } = gridEdges(data);
  // Smoothed layers draw one pixel per cell and let the browser upscale them softly.
  const width = data.lon.length * (scale.smooth ? 1 : 3);
  const top = mercatorY(north);
  const bottom = mercatorY(south);
  const lonSpan = (east - west) * Math.PI / 180;
  const height = Math.max(1, Math.round(width * (top - bottom) / lonSpan));
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (!context) return "";
  const cellWidth = width / data.lon.length;
  data.lat.forEach((latitude, i) => {
    const y0 = (top - mercatorY(latitude + dLat / 2)) / (top - bottom) * height;
    const y1 = (top - mercatorY(latitude - dLat / 2)) / (top - bottom) * height;
    data.z[i].forEach((value, j) => {
      if (value === null) return;
      const [r, g, b] = colorFor((value - scale.min) / (scale.max - scale.min), scale.ramp);
      context.fillStyle = `rgb(${r},${g},${b})`;
      context.fillRect(Math.floor(j * cellWidth), Math.floor(y0), Math.ceil(cellWidth), Math.ceil(y1 - y0) + 1);
    });
  });
  return canvas.toDataURL();
}

function RasterLayer({ raster, scale }: { raster: MapRaster | null; scale: RasterScale }) {
  const map = useMap();
  const readout = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    const pane = map.getPane("raster") || map.createPane("raster");
    pane.style.zIndex = "405";
    pane.style.pointerEvents = "none";
    if (!raster || !raster.lat.length || !raster.lon.length) return;
    const { south, north, west, east } = gridEdges(raster);
    const overlay = L.imageOverlay(rasterImage(raster, scale), [[south, west], [north, east]],
      { opacity: scale.opacity, pane: "raster", interactive: false, className: scale.smooth ? "raster-smooth" : "" }).addTo(map);
    const move = (event: L.LeafletMouseEvent) => {
      if (!readout.current) return;
      const value = valueAtCoordinate(raster, event.latlng.lat, event.latlng.lng);
      readout.current.textContent = `${event.latlng.lat.toFixed(2)}, ${event.latlng.lng.toFixed(2)} · `
        + (value === null ? "no data" : `${value.toFixed(1)} ${scale.unit}`);
    };
    const leave = () => { if (readout.current) readout.current.textContent = ""; };
    map.on("mousemove", move).on("mouseout", leave);
    return () => { map.removeLayer(overlay); map.off("mousemove", move).off("mouseout", leave); leave(); };
  }, [map, raster, scale]);
  return raster ? <div ref={readout} className="map-readout" aria-live="off" /> : null;
}

function MapContents({ mode, location, municipalityLayer, onSelection, view, onView, readOnly }: Omit<Props, "raster" | "scale">) {
  const map = useMap();
  const selection = useRef<L.Layer | null>(null);
  const selectionJSON = useRef("");
  const applyingView = useRef(false);
  const framedRegion = useRef("");
  const [boundaryError, setBoundaryError] = useState("");
  const drawing = (mode === "bbox" || mode === "polygon") && location === null;

  useEffect(() => {
    const move = () => {
      if (applyingView.current) return;
      const center = map.getCenter();
      const next = { latitude: center.lat, longitude: center.lng, zoom: map.getZoom() };
      if (!view || !sameView(view, next)) onView(next);
    };
    const click = (event: L.LeafletMouseEvent) => {
      if (mode === "point" && !readOnly) onSelection({ type: "point", latitude: event.latlng.lat, longitude: event.latlng.lng });
    };
    map.on("moveend", move).on("click", click);
    return () => { map.off("moveend", move).off("click", click); };
  }, [map, mode, onSelection, onView, view, readOnly]);

  useEffect(() => {
    if (!view) return;
    const center = map.getCenter();
    if (sameView(view, { latitude: center.lat, longitude: center.lng, zoom: map.getZoom() })) return;
    applyingView.current = true;
    map.setView([view.latitude, view.longitude], view.zoom, { animate: false });
    applyingView.current = false;
  }, [map, view]);

  useEffect(() => {
    const observer = new ResizeObserver(() => map.invalidateSize({ pan: false }));
    observer.observe(map.getContainer());
    return () => observer.disconnect();
  }, [map]);

  useEffect(() => {
    const policy = mapLayerPolicy(mode);
    for (const name of ["states", "municipalities", "selection"] as const) {
      const pane = map.getPane(name) || map.createPane(name);
      pane.style.zIndex = String(policy[name]);
      pane.style.pointerEvents = !readOnly && (name === "selection" || policy.boundariesInteractive) ? "auto" : "none";
    }
  }, [map, mode, readOnly]);

  useEffect(() => {
    if (readOnly) return;
    map.pm.addControls({ position: "topleft", drawMarker: false, drawCircle: false, drawCircleMarker: false,
      drawPolyline: false, drawText: false, drawRectangle: mode === "bbox", drawPolygon: mode === "polygon",
      editMode: mode === "bbox" || mode === "polygon", removalMode: mode === "bbox" || mode === "polygon",
      dragMode: false, cutPolygon: false, rotateMode: false });
    map.pm.setGlobalOptions({ allowSelfIntersection: false, snappable: false, panes: { layerPane: "selection" } });
    const create: L.PM.CreateEventHandler = event => {
      if (!(event.layer instanceof L.Polygon)) return;
      const geometry = event.layer.toGeoJSON().geometry;
      map.removeLayer(event.layer);
      onSelection(drawnSelection(geometry, event.shape === "Rectangle"));
    };
    map.on("pm:create", create);
    // An empty shape selection starts drawing right away, so the icon is all the user needs.
    if (drawing) map.pm.enableDraw(mode === "bbox" ? "Rectangle" : "Polygon");
    return () => {
      map.off("pm:create", create);
      map.pm.disableDraw();
      if (map.pm.globalEditModeEnabled()) map.pm.disableGlobalEditMode();
      if (map.pm.globalRemovalModeEnabled()) map.pm.disableGlobalRemovalMode();
      map.pm.removeControls();
    };
  }, [map, mode, onSelection, drawing, readOnly]);

  useEffect(() => {
    const serialized = JSON.stringify(location);
    if (selectionJSON.current === serialized) return;
    selectionJSON.current = serialized;
    if (selection.current) map.removeLayer(selection.current);
    selection.current = null;
    if (!canMapSelection(location)) return;
    const style = { color: "#175b91", weight: 3, fillOpacity: 0.18, pane: "selection" };
    let layer: L.Layer | null = null;
    if (location?.type === "point") {
      layer = L.circleMarker([location.latitude, location.longitude], { ...style, radius: 7, pmIgnore: true });
    } else if (location?.type === "bbox") {
      layer = L.rectangle([[location.south, location.west], [location.north, location.east]], { ...style, pmIgnore: readOnly });
    } else if (location?.type === "polygon") {
      layer = L.geoJSON(location.geometry, { style, pmIgnore: readOnly }).getLayers()[0];
    }
    // A selection drawn elsewhere is framed here too, so both maps show the same area.
    if (readOnly && layer && "getBounds" in layer) map.fitBounds((layer as L.Polygon).getBounds(), { padding: [16, 16], maxZoom: 11 });
    if (layer instanceof L.Polygon && !readOnly) {
      const current = layer;
      const changed = () => {
        const next = drawnSelection(current.toGeoJSON().geometry, current instanceof L.Rectangle);
        selectionJSON.current = JSON.stringify(next);
        onSelection(next);
      };
      current.on("pm:edit", changed);
      current.on("pm:remove", () => {
        selectionJSON.current = JSON.stringify(null);
        selection.current = null;
        onSelection(null);
      });
    }
    if (layer) layer.addTo(map);
    selection.current = layer;
  }, [map, location, onSelection, readOnly]);

  useEffect(() => () => {
    if (selection.current) map.removeLayer(selection.current);
    selection.current = null;
    selectionJSON.current = "";
  }, [map]);

  useEffect(() => {
    const controller = new AbortController();
    const layers: L.Layer[] = [];
    const add = async (state: string | null) => {
      try {
        const data = await loadBoundaries(state, controller.signal);
        if (controller.signal.aborted) return;
        const overlay = L.geoJSON(data, {
          pmIgnore: true,
          pane: state === null ? "states" : "municipalities",
          interactive: !readOnly && mapLayerPolicy(mode).boundariesInteractive,
          style: feature => {
            const code = String(feature?.properties?.CVEGEO ?? feature?.properties?.CVE_ENT ?? "");
            const active = location?.type === "region" && (location.code === "00" || location.code === code);
            return { color: active ? "#175b91" : "#526b79", weight: active ? 3 : 1,
              fillOpacity: active ? 0.22 : 0.015 };
          },
          onEachFeature: (feature, layer) => {
            const label = document.createElement("span");
            label.textContent = String(feature.properties?.NOMGEO ?? "");
            layer.bindTooltip(label);
            layer.on("click", (event: L.LeafletMouseEvent) => {
              if (mode !== "region" || readOnly) return;
              L.DomEvent.stopPropagation(event.originalEvent);
              onSelection({ type: "region", code: String(feature.properties?.CVEGEO ?? feature.properties?.CVE_ENT) });
            });
          },
        }).addTo(map);
        layers.push(overlay);
        // Frame the chosen state (state layer) or municipality (municipal layer) once per new selection.
        const code = location?.type === "region" ? location.code : "";
        const ownsCode = code.length === 5 ? state !== null : state === null;
        if (code && ownsCode && framedRegion.current !== code) {
          const bounds = code === "00" ? overlay.getBounds() : L.featureGroup(overlay.getLayers().filter(layer => {
            const props = (layer as L.GeoJSON & { feature?: GeoJSON.Feature }).feature?.properties;
            return String(props?.CVEGEO ?? props?.CVE_ENT ?? "") === code;
          })).getBounds();
          if (bounds.isValid()) {
            framedRegion.current = code;
            map.fitBounds(bounds, { padding: [16, 16], maxZoom: 11 });
          }
        }
      } catch (error) {
        if (!controller.signal.aborted) setBoundaryError(error instanceof Error ? error.message : "Could not load boundaries.");
      }
    };
    if (location?.type !== "region") framedRegion.current = "";
    void add(null);
    if (municipalityLayer) void add(municipalityLayer);
    return () => { controller.abort(); layers.forEach(layer => map.removeLayer(layer)); };
  }, [map, mode, municipalityLayer, location, onSelection, readOnly]);

  return boundaryError ? <div className="map-notice" role="status">INEGI boundaries unavailable. Use coordinates or the region selectors. {boundaryError}</div> : null;
}

export default function SelectionMap({ raster, scale, ...props }: Props) {
  return (
    <MapContainer center={[23.5, -102]} zoom={5} className="selection-map" scrollWheelZoom={false}>
      <TileLayer
        url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
        attribution="Tiles &copy; Esri, Maxar, Earthstar Geographics. Boundaries: INEGI."
        maxZoom={18}
      />
      <RasterLayer raster={raster} scale={scale} />
      <MapContents {...props} />
    </MapContainer>
  );
}
