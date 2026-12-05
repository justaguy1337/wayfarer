import { useEffect, useMemo } from "react";
import { MapContainer, TileLayer, CircleMarker, Popup, Polyline, useMap } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import "./TripMap.css";

const DAY_COLORS = ["#e8a33d", "#4fbdb0", "#d9737c", "#7c9fd9", "#c7a3e8", "#8fd67a", "#e8d33d", "#d38fe8"];

function FitStops({ paths }) {
  const map = useMap();
  useEffect(() => {
    map.fitBounds(Object.values(paths).flat(), { padding: [20, 20], maxZoom: 12, animate: false });
  }, [map, paths]);
  return null;
}

export default function TripMap({ days }) {
  const { points, paths } = useMemo(() => {
    const points = [];
    const paths = {};
    days.forEach((day, index) => {
      day.activities.forEach((activity) => {
        if (activity.lat == null || activity.lon == null) return;
        points.push({ ...activity, day: day.day_number, color: DAY_COLORS[index % DAY_COLORS.length] });
        (paths[day.day_number] ??= []).push([activity.lat, activity.lon]);
      });
    });
    return { points, paths };
  }, [days]);

  if (points.length === 0) {
    return <div className="map-empty">No located activities to show yet.</div>;
  }

  return (
    <div className="map-wrap">
      <MapContainer center={[points[0].lat, points[0].lon]} zoom={12} scrollWheelZoom={false} style={{ height: "100%", width: "100%" }}>
        <FitStops paths={paths} />
        <TileLayer
          attribution='&copy; OpenStreetMap contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        {Object.entries(paths).map(([day, path]) => (
          <Polyline key={day} positions={path} pathOptions={{ color: DAY_COLORS[(day - 1) % DAY_COLORS.length], weight: 2, opacity: 0.5, dashArray: "4 6" }} />
        ))}
        {points.map((p, i) => (
          <CircleMarker
            key={i}
            center={[p.lat, p.lon]}
            radius={7}
            pathOptions={{ color: p.color, fillColor: p.color, fillOpacity: 0.85, weight: 1.5 }}
          >
            <Popup>
              <strong>{p.name}</strong>
              <br />
              Day {p.day} · {p.start_time}
            </Popup>
          </CircleMarker>
        ))}
      </MapContainer>
    </div>
  );
}
