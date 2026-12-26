// Interactive 2D Biblical Atlas Engine (Leaflet + Canvas + Offline Vector Basemap)
import { CATEGORY_META, ERAS, TWELVE_TRIBES, escapeHtml } from "./bible-data-extras.js";

const EMPIRE_PALETTE = [
  "#7aa2f7", "#bb9af7", "#7dcfff", "#4ade80", "#fbbf24",
  "#f97316", "#fb7185", "#2dd4bf", "#a78bfa", "#38bdf8",
];

function hashColor(name) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = ((h << 5) - h + name.charCodeAt(i)) | 0;
  return EMPIRE_PALETTE[Math.abs(h) % EMPIRE_PALETTE.length];
}

export class BiblicalMap2D {
  constructor(containerId, { onSelectPlace, onSelectJourneyStop }) {
    this.containerId = containerId;
    this.onSelectPlace = onSelectPlace;
    this.onSelectJourneyStop = onSelectJourneyStop;

    this.map = null;
    this.renderer = null;
    this.basemaps = {};
    this.activeBasemap = null;

    this.layers = {
      offlineLand: null,
      geometries: null,
      era: null,
      eraLabels: null,
      tribes: null,
      places: null,
      journey: null,
      highlight: null,
    };

    this.eraCache = new Map();
    this.places = [];
    this.geometries = null;
    this.activeJourney = null;
    this.journeyMarkerAnim = null;
    this.journeyStopIdx = 0;
  }

  async init(places, geometries, worldTopo) {
    this.places = places;
    this.geometries = geometries;

    this.renderer = L.canvas({ padding: 0.4 });
    this.map = L.map(this.containerId, {
      center: [32.2, 35.8],
      zoom: 6,
      minZoom: 2,
      maxZoom: 16,
      preferCanvas: true,
      zoomControl: true,
      worldCopyJump: true,
    });

    // Offline-first crisp TokyoNight vector coastlines
    this.layers.offlineLand = L.layerGroup().addTo(this.map);
    if (worldTopo && window.topojson) {
      const countries = topojson.feature(worldTopo, worldTopo.objects.countries);
      L.geoJSON(countries, {
        renderer: this.renderer,
        interactive: false,
        style: {
          fillColor: "#1a2133",
          fillOpacity: 1,
          color: "#334263",
          weight: 0.85,
        },
      }).addTo(this.layers.offlineLand);

      // Subtle lat/lng graticule
      const gratLines = [];
      for (let lat = -60; lat <= 80; lat += 10) {
        gratLines.push([[lat, -180], [lat, 180]]);
      }
      for (let lng = -180; lng <= 180; lng += 10) {
        gratLines.push([[-65, lng], [80, lng]]);
      }
      L.polyline(gratLines, {
        renderer: this.renderer,
        interactive: false,
        color: "#222b42",
        weight: 0.6,
        opacity: 0.55,
      }).addTo(this.layers.offlineLand);
    }

    // Optional online tile basemaps
    this.basemaps = {
      offline: null,
      dark: L.tileLayer("https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png", {
        maxZoom: 19,
        subdomains: "abcd",
        attribution: "&copy; OpenStreetMap &copy; CARTO",
      }),
      satellite: L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
        maxZoom: 18,
        attribution: "Tiles &copy; Esri",
      }),
      topo: L.tileLayer("https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", {
        maxZoom: 16,
        attribution: "&copy; OpenTopoMap (CC-BY-SA)",
      }),
    };

    // Layer stacking order
    this.layers.era = L.layerGroup().addTo(this.map);
    this.layers.eraLabels = L.layerGroup().addTo(this.map);
    this.layers.tribes = L.layerGroup();
    this.layers.geometries = L.layerGroup().addTo(this.map);
    this.layers.places = L.layerGroup().addTo(this.map);
    this.layers.journey = L.layerGroup().addTo(this.map);
    this.layers.highlight = L.layerGroup().addTo(this.map);

    this.buildTribesLayer();
    this.renderGeometries(true);
    this.renderPlaces(this.places);
  }

  setBasemap(key) {
    if (this.activeBasemap && this.map.hasLayer(this.activeBasemap)) {
      this.map.removeLayer(this.activeBasemap);
    }
    this.activeBasemap = this.basemaps[key] || null;
    if (key === "offline") {
      if (!this.map.hasLayer(this.layers.offlineLand)) this.layers.offlineLand.addTo(this.map);
    } else if (this.activeBasemap) {
      if (this.map.hasLayer(this.layers.offlineLand)) this.map.removeLayer(this.layers.offlineLand);
      this.activeBasemap.addTo(this.map);
      this.activeBasemap.bringToBack();
    }
  }

  buildTribesLayer() {
    this.layers.tribes.clearLayers();
    for (const t of TWELVE_TRIBES) {
      const poly = L.polygon(t.coords, {
        renderer: this.renderer,
        color: t.color,
        weight: 1.6,
        dashArray: "5 4",
        fillColor: t.color,
        fillOpacity: 0.14,
      });
      poly.bindTooltip(`<b>Tribe of ${escapeHtml(t.name)}</b><br><span style="color:#94a3b8">Joshua 13–21 allotment</span>`, {
        className: "atlas-tooltip",
        sticky: true,
      });
      poly.addTo(this.layers.tribes);

      const center = poly.getBounds().getCenter();
      L.marker(center, {
        interactive: false,
        icon: L.divIcon({
          className: "tribe-label-icon",
          html: escapeHtml(t.name),
          iconSize: [80, 16],
          iconAnchor: [40, 8],
        }),
      }).addTo(this.layers.tribes);
    }
  }

  setTribesVisible(visible) {
    if (visible) this.layers.tribes.addTo(this.map);
    else this.map.removeLayer(this.layers.tribes);
  }

  setGeometriesVisible(visible) {
    if (visible) this.layers.geometries.addTo(this.map);
    else this.map.removeLayer(this.layers.geometries);
  }

  renderGeometries(visible = true) {
    this.layers.geometries.clearLayers();
    if (!visible || !this.geometries) return;

    L.geoJSON(this.geometries, {
      renderer: this.renderer,
      style: (feat) => {
        const cat = feat.properties?.cat || "other";
        const isLine = feat.geometry?.type.includes("Line");
        if (cat === "water") {
          return {
            color: "#38bdf8",
            weight: isLine ? 2.1 : 1.1,
            opacity: isLine ? 0.8 : 0.65,
            fillColor: "#0c4a6e",
            fillOpacity: 0.42,
          };
        }
        if (cat === "region") {
          return {
            color: "#bb9af7",
            weight: 0.8,
            opacity: 0.35,
            dashArray: "3 4",
            fillColor: "#bb9af7",
            fillOpacity: 0.04,
          };
        }
        if (cat === "road") {
          return { color: "#fbbf24", weight: 1.5, opacity: 0.65, dashArray: "6 4" };
        }
        if (cat === "mountain") {
          return { color: "#f97316", weight: 1.0, opacity: 0.5, fillColor: "#f97316", fillOpacity: 0.1 };
        }
        return {
          color: "#7dcfff",
          weight: isLine ? 1.5 : 0.8,
          opacity: 0.4,
          fillColor: "#7dcfff",
          fillOpacity: 0.06,
        };
      },
      onEachFeature: (feat, layer) => {
        const name = feat.properties?.name;
        const type = (feat.properties?.types || []).join(", ");
        if (name) {
          layer.bindTooltip(`<b>${escapeHtml(name)}</b>${type ? ` <span style="color:#94a3b8">(${escapeHtml(type)})</span>` : ""}`, {
            className: "atlas-tooltip",
            sticky: true,
          });
          layer.on("click", () => {
            const p = this.places.find((x) => x.id === feat.properties.id);
            if (p && this.onSelectPlace) this.onSelectPlace(p);
          });
        }
      },
    }).addTo(this.layers.geometries);
  }

  renderPlaces(filteredPlaces) {
    this.layers.places.clearLayers();
    const markers = [];
    for (const p of filteredPlaces) {
      if (p.lat == null || p.lng == null) continue;
      const meta = CATEGORY_META[p.cat] || CATEGORY_META.other;
      const boost = Math.min(5.5, Math.log10(Math.max(1, p.vCount)) * 1.9);
      const radius = meta.radius + boost;
      const marker = L.circleMarker([p.lat, p.lng], {
        renderer: this.renderer,
        radius,
        fillColor: meta.color,
        color: "#0e111a",
        weight: 1.1,
        opacity: 0.95,
        fillOpacity: p.vCount > 25 ? 0.95 : 0.82,
      });
      marker.bindTooltip(
        `<div style="line-height:1.3"><b>${escapeHtml(p.name)}</b>` +
        `<div style="font-size:10.5px;color:#94a3b8">${escapeHtml(meta.label)} · ${p.vCount} verse${p.vCount === 1 ? "" : "s"}</div></div>`,
        { className: "atlas-tooltip", direction: "top", offset: [0, -radius] }
      );
      marker.on("click", () => {
        if (this.onSelectPlace) this.onSelectPlace(p);
        this.highlightPlace(p);
      });
      markers.push(marker);
    }
    for (const m of markers) m.addTo(this.layers.places);
  }

  async setEra(eraId) {
    this.layers.era.clearLayers();
    this.layers.eraLabels.clearLayers();
    const era = ERAS.find((e) => e.id === eraId);
    if (!era || !era.file) return;

    let gj = this.eraCache.get(era.id);
    if (!gj) {
      try {
        const res = await fetch(era.file);
        gj = await res.json();
        this.eraCache.set(era.id, gj);
      } catch (err) {
        console.warn("Failed to load era file:", era.file, err);
        return;
      }
    }

    const labelSeen = new Map();
    L.geoJSON(gj, {
      renderer: this.renderer,
      style: (feat) => {
        const nm = feat.properties?.name || "Unknown";
        const c = hashColor(feat.properties?.partof || nm);
        return {
          color: c,
          weight: 1.2,
          opacity: 0.72,
          fillColor: c,
          fillOpacity: 0.14,
        };
      },
      onEachFeature: (feat, layer) => {
        const nm = feat.properties?.name || "";
        if (!nm) return;
        layer.bindTooltip(`<b>${escapeHtml(nm)}</b><br><span style="color:#94a3b8">${escapeHtml(era.title)} (${escapeHtml(era.date)})</span>`, {
          className: "atlas-tooltip",
          sticky: true,
        });
        try {
          const b = layer.getBounds();
          const area = Math.abs((b.getNorth() - b.getSouth()) * (b.getEast() - b.getWest()));
          if (area > 4 && (!labelSeen.has(nm) || labelSeen.get(nm).area < area)) {
            labelSeen.set(nm, { area, center: b.getCenter() });
          }
        } catch (_) {}
      },
    }).addTo(this.layers.era);

    // Add readable empire labels near Biblical world
    for (const [nm, info] of labelSeen.entries()) {
      const { lat, lng } = info.center;
      if (lat < 10 || lat > 55 || lng < -15 || lng > 75) continue;
      L.marker([lat, lng], {
        interactive: false,
        icon: L.divIcon({
          className: "era-label-icon",
          html: escapeHtml(nm),
          iconSize: [140, 18],
          iconAnchor: [70, 9],
        }),
      }).addTo(this.layers.eraLabels);
    }
  }

  setJourney(journey) {
    this.stopJourneyAnim();
    this.layers.journey.clearLayers();
    this.activeJourney = journey;
    this.journeyStopIdx = 0;
    if (!journey) return;

    const latlngs = journey.stops.map((s) => [s.lat, s.lng]);
    // Outer glow line
    L.polyline(latlngs, {
      renderer: this.renderer,
      color: journey.color,
      weight: 7,
      opacity: 0.25,
    }).addTo(this.layers.journey);

    // Crisp dashed route line
    const route = L.polyline(latlngs, {
      renderer: this.renderer,
      color: journey.color,
      weight: 2.8,
      opacity: 0.95,
      dashArray: "8 6",
    }).addTo(this.layers.journey);

    journey.stops.forEach((s, i) => {
      const pin = L.marker([s.lat, s.lng], {
        icon: L.divIcon({
          className: "journey-stop-pin",
          html: `<div style="width:22px;height:22px;border-radius:50%;background:#12141c;border:2px solid ${journey.color};color:${journey.color};font-size:11px;font-weight:800;display:grid;place-items:center;box-shadow:0 2px 8px rgba(0,0,0,.75)">${i + 1}</div>`,
          iconSize: [22, 22],
          iconAnchor: [11, 11],
        }),
      });
      pin.bindTooltip(`<b>${i + 1}. ${escapeHtml(s.name)}</b><br><span style="color:#fbbf24">${escapeHtml(s.ref)}</span>`, {
        className: "atlas-tooltip",
        direction: "top",
        offset: [0, -11],
      });
      pin.on("click", () => {
        this.journeyStopIdx = i;
        if (this.onSelectJourneyStop) this.onSelectJourneyStop(journey, i);
      });
      pin.addTo(this.layers.journey);
    });

    this.map.fitBounds(route.getBounds().pad(0.24));
    if (this.onSelectJourneyStop) this.onSelectJourneyStop(journey, 0);
  }

  focusJourneyStop(index) {
    if (!this.activeJourney) return;
    const stop = this.activeJourney.stops[index];
    if (!stop) return;
    this.journeyStopIdx = index;
    this.map.flyTo([stop.lat, stop.lng], Math.max(this.map.getZoom(), 7), { duration: 0.8 });
    this.layers.highlight.clearLayers();
    L.circleMarker([stop.lat, stop.lng], {
      renderer: this.renderer,
      radius: 18,
      color: this.activeJourney.color,
      weight: 2.5,
      fillColor: this.activeJourney.color,
      fillOpacity: 0.2,
    }).addTo(this.layers.highlight);
  }

  stopJourneyAnim() {
    if (this.journeyMarkerAnim) {
      clearInterval(this.journeyMarkerAnim);
      this.journeyMarkerAnim = null;
    }
  }

  highlightPlace(p) {
    this.layers.highlight.clearLayers();
    if (!p || p.lat == null || p.lng == null) return;
    L.circleMarker([p.lat, p.lng], {
      renderer: this.renderer,
      radius: 16,
      color: "#fbbf24",
      weight: 2.4,
      fillColor: "#fbbf24",
      fillOpacity: 0.16,
    }).addTo(this.layers.highlight);
    if (p.alts) {
      for (const alt of p.alts) {
        L.polyline([[p.lat, p.lng], [alt.lat, alt.lng]], {
          renderer: this.renderer,
          color: "#94a3b8",
          weight: 1.2,
          dashArray: "4 4",
        }).addTo(this.layers.highlight);
        L.circleMarker([alt.lat, alt.lng], {
          renderer: this.renderer,
          radius: 4.5,
          color: "#fbbf24",
          weight: 1.3,
          fillColor: "#141722",
          fillOpacity: 0.9,
        })
          .bindTooltip(`Alt. candidate: <b>${escapeHtml(alt.modernName)}</b> (score ${alt.score})`, { className: "atlas-tooltip" })
          .addTo(this.layers.highlight);
      }
    }
  }

  flyToPlace(p, zoom = 9) {
    if (!p || p.lat == null || p.lng == null) return;
    this.map.flyTo([p.lat, p.lng], zoom, { duration: 0.85 });
    this.highlightPlace(p);
  }

  setPresetView(preset) {
    const views = {
      world:     [[31.5, 31.0], 4],
      holyland:  [[31.9, 35.25], 8],
      jerusalem: [[31.7767, 35.2342], 14],
      galilee:   [[32.82, 35.56], 11],
      egypt:     [[29.8, 32.8], 7],
      babylon:   [[33.0, 44.0], 6],
      med:       [[37.0, 24.5], 5],
    };
    const v = views[preset];
    if (v) this.map.flyTo(v[0], v[1], { duration: 0.85 });
  }

  resize() {
    if (this.map) setTimeout(() => this.map.invalidateSize(), 60);
  }
}
