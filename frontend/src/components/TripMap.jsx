import { useEffect, useRef, useState } from "react";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "./TripMap.css";

const STYLE_URL = "https://tiles.openfreemap.org/styles/positron";
const LANGUAGE = navigator.language.slice(0, 2);

function showReaderLanguage(map) {
  for (const layer of map.getStyle().layers) {
    if (JSON.stringify(layer.layout?.["text-field"] ?? "").includes("name")) {
      map.setLayoutProperty(layer.id, "text-field", [
        "coalesce", ["get", `name:${LANGUAGE}`], ["get", "name:en"], ["get", "name:latin"],
        // Small streets often have no English name. No label is better than one the reader can't read.
        LANGUAGE === "en" ? ["case", ["has", "name:nonlatin"], "", ["get", "name"]] : ["get", "name"],
      ]);
    }
  }
}

const located = (day) => day.activities.filter((a) => a.lat != null && a.lon != null);

export default function TripMap({ days, selected, onSelect }) {
  const boxRef = useRef(null);
  const [view, setView] = useState(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let map;
    let closed = false;
    let loaded = false;
    // Loaded separately because the map library is larger than the rest of the app.
    Promise.all([import("maplibre-gl"), import("maplibre-gl/dist/maplibre-gl.css")])
      .then(([library]) => {
        if (closed) return;
        library.setWorkerUrl(workerUrl);
        map = new library.Map({
          container: boxRef.current, style: STYLE_URL, center: [0, 20], zoom: 1,
          cooperativeGestures: true, attributionControl: { compact: true },
        });
        map.addControl(new library.NavigationControl({ showCompass: false }), "top-right");
        map.on("error", () => !loaded && setFailed(true));
        map.on("load", () => {
          loaded = true;
          setFailed(false);
          showReaderLanguage(map);
          map.addSource("route", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
          map.addLayer({
            id: "route", type: "line", source: "route",
            layout: { "line-cap": "round", "line-join": "round" },
            paint: { "line-color": "#4d42c0", "line-width": 3 },
          });
          setView({ library, map });
        });
      })
      .catch(() => !closed && setFailed(true));
    return () => {
      closed = true;
      map?.remove();
    };
  }, []);

  useEffect(() => {
    if (!view) return;
    const { library, map } = view;
    const markers = [];
    const add = (activity, className, label, onClick) => {
      const el = document.createElement(onClick ? "button" : "div");
      el.className = className;
      el.title = label;
      if (onClick) {
        el.tabIndex = -1; // the date strip does the same job from the keyboard
        el.addEventListener("click", onClick);
      }
      markers.push(new library.Marker({ element: el }).setLngLat([activity.lon, activity.lat]).addTo(map));
      return el;
    };

    days.forEach((day, index) => {
      if (index === selected) return;
      located(day).forEach((a) => add(a, "map-dot", `Day ${day.day_number}: ${a.name}`, () => onSelect(index)));
    });
    const today = days[selected];
    today.activities.forEach((a, i) => {
      if (a.lat != null && a.lon != null) add(a, "map-stop", a.name).textContent = i + 1;
    });

    const path = located(today).map((a) => [a.lon, a.lat]);
    map.getSource("route").setData({
      type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: path.length > 1 ? path : [] },
    });

    const focus = path.length ? path : days.flatMap(located).map((a) => [a.lon, a.lat]);
    const fit = (duration) => {
      if (!focus.length || !map.getContainer().clientHeight) return;
      const bounds = focus.reduce((b, point) => b.extend(point), new library.LngLatBounds(focus[0], focus[0]));
      map.fitBounds(bounds, { padding: 48, maxZoom: 15.5, duration });
    };
    // On phones the plan can be built while its tab is hidden, so fit again once it has a size.
    const refit = () => fit(0);
    fit(600);
    map.on("resize", refit);
    return () => {
      map.off("resize", refit);
      markers.forEach((marker) => marker.remove());
    };
  }, [view, days, selected, onSelect]);

  return (
    <div className="trip-map">
      <div ref={boxRef} className="trip-map-box" />
      {failed && <p>The map couldn't load. Your plan is still complete.</p>}
    </div>
  );
}
