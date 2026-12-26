// Interactive 3D Biblical World Globe (Three.js + Relief Bump + Animated Journey Arcs)
import * as THREE from "three";
import { OrbitControls } from "../vendor/three/OrbitControls.js";
import { CATEGORY_META, ERAS } from "./bible-data-extras.js";

const R = 10; // Globe radius

function latLngToVec3(lat, lng, radius = R) {
  const phi = (90 - lat) * (Math.PI / 180);
  const theta = (lng + 180) * (Math.PI / 180);
  return new THREE.Vector3(
    -radius * Math.sin(phi) * Math.cos(theta),
    radius * Math.cos(phi),
    radius * Math.sin(phi) * Math.sin(theta)
  );
}

export class BiblicalGlobe3D {
  constructor(container, tooltipEl, { onSelectPlace }) {
    this.container = container;
    this.tooltipEl = tooltipEl;
    this.onSelectPlace = onSelectPlace;

    this.scene = null;
    this.camera = null;
    this.renderer = null;
    this.controls = null;
    this.globeMesh = null;
    this.textures = {};
    this.active = false;
    this.animId = null;

    this.placeGroup = new THREE.Group();
    this.eraGroup = new THREE.Group();
    this.journeyGroup = new THREE.Group();
    this.eraCache = new Map();

    this.pickable = [];
    this.instancedMesh = null;
    this.visiblePlaces = [];
    this.journeyPulses = [];
    this.autoRotate = false;
    this.flyTarget = null;

    this.raycaster = new THREE.Raycaster();
    this.mouse = new THREE.Vector2(-99, -99);
  }

  async init(places) {
    this.allPlaces = places;

    const w = this.container.clientWidth || 900;
    const h = this.container.clientHeight || 600;

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color("#0b0f19");

    this.camera = new THREE.PerspectiveCamera(42, w / h, 0.2, 400);
    // Start focused on the Holy Land / Eastern Mediterranean!
    const initPos = latLngToVec3(31.5, 35.5, 22);
    this.camera.position.copy(initPos);

    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    this.renderer.setSize(w, h);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.container.appendChild(this.renderer.domElement);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.06;
    this.controls.minDistance = 11.4;
    this.controls.maxDistance = 42;
    this.controls.rotateSpeed = 0.55;
    this.controls.zoomSpeed = 0.85;
    this.controls.enablePan = false;
    this.controls.addEventListener("start", () => {
      this.flyTarget = null;
    });

    // Lighting
    const ambient = new THREE.AmbientLight(0xb8c9f0, 0.95);
    const keyLight = new THREE.DirectionalLight(0xfff4dd, 1.35);
    keyLight.position.set(28, 22, 32);
    const rimLight = new THREE.DirectionalLight(0x7dcfff, 0.6);
    rimLight.position.set(-28, -10, -24);
    this.scene.add(ambient, keyLight, rimLight);

    // Starfield
    this.addStars();

    // Load local textures
    const loader = new THREE.TextureLoader();
    const loadTex = (url) =>
      new Promise((resolve) => {
        loader.load(url, (t) => {
          t.colorSpace = THREE.SRGBColorSpace;
          resolve(t);
        }, undefined, () => resolve(null));
      });
    const loadBump = (url) =>
      new Promise((resolve) => loader.load(url, resolve, undefined, () => resolve(null)));

    const [darkTex, marbleTex, nightTex, bumpTex] = await Promise.all([
      loadTex("assets/earth-dark.jpg"),
      loadTex("assets/earth-blue-marble.jpg"),
      loadTex("assets/earth-night.jpg"),
      loadBump("assets/earth-topology.png"),
    ]);
    this.textures = { dark: darkTex, marble: marbleTex, night: nightTex, bump: bumpTex };

    const globeGeo = new THREE.SphereGeometry(R, 96, 64);
    const globeMat = new THREE.MeshStandardMaterial({
      map: darkTex || marbleTex || null,
      color: darkTex ? 0x9bb8e8 : 0x1a2234,
      bumpMap: bumpTex || null,
      bumpScale: 0.28,
      roughness: 0.78,
      metalness: 0.14,
    });
    this.globeMesh = new THREE.Mesh(globeGeo, globeMat);
    this.scene.add(this.globeMesh);

    // Crisp lat/lng graticule ring lines
    this.addGraticule();

    // Atmospheric Fresnel Glow Shell
    const atmoGeo = new THREE.SphereGeometry(R * 1.075, 64, 48);
    const atmoMat = new THREE.ShaderMaterial({
      vertexShader: `
        varying vec3 vNormal;
        void main() {
          vNormal = normalize(normalMatrix * normal);
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }
      `,
      fragmentShader: `
        varying vec3 vNormal;
        void main() {
          float intensity = pow(0.62 - dot(vNormal, vec3(0.0, 0.0, 1.0)), 3.2);
          gl_FragColor = vec4(0.45, 0.72, 1.0, 1.0) * intensity * 0.9;
        }
      `,
      blending: THREE.AdditiveBlending,
      side: THREE.BackSide,
      transparent: true,
      depthWrite: false,
    });
    this.scene.add(new THREE.Mesh(atmoGeo, atmoMat));

    this.scene.add(this.eraGroup, this.placeGroup, this.journeyGroup);

    this.renderPlaces(places);

    // Events
    const el = this.renderer.domElement;
    el.addEventListener("pointermove", (e) => this.onPointerMove(e));
    el.addEventListener("click", (e) => this.onClick(e));
    window.addEventListener("resize", () => this.resize());
  }

  addStars() {
    const count = 2200;
    const positions = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      const r = 90 + Math.random() * 140;
      const th = Math.random() * Math.PI * 2;
      const ph = Math.acos(2 * Math.random() - 1);
      positions[i * 3] = r * Math.sin(ph) * Math.cos(th);
      positions[i * 3 + 1] = r * Math.cos(ph);
      positions[i * 3 + 2] = r * Math.sin(ph) * Math.sin(th);
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    const mat = new THREE.PointsMaterial({ color: 0xcbd5f5, size: 0.45, transparent: true, opacity: 0.75 });
    this.scene.add(new THREE.Points(geo, mat));
  }

  addGraticule() {
    const mat = new THREE.LineBasicMaterial({ color: 0x7aa2f7, transparent: true, opacity: 0.08 });
    for (let lat = -60; lat <= 60; lat += 30) {
      const pts = [];
      for (let lng = -180; lng <= 180; lng += 4) pts.push(latLngToVec3(lat, lng, R + 0.02));
      this.scene.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), mat));
    }
    for (let lng = -180; lng < 180; lng += 30) {
      const pts = [];
      for (let lat = -80; lat <= 80; lat += 4) pts.push(latLngToVec3(lat, lng, R + 0.02));
      this.scene.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), mat));
    }
  }

  setTextureMode(mode) {
    if (!this.globeMesh) return;
    const mat = this.globeMesh.material;
    if (mode === "marble" && this.textures.marble) {
      mat.map = this.textures.marble;
      mat.color.setHex(0xffffff);
      mat.bumpScale = 0.4;
    } else if (mode === "night" && this.textures.night) {
      mat.map = this.textures.night;
      mat.color.setHex(0xffffff);
      mat.bumpScale = 0.18;
    } else {
      mat.map = this.textures.dark || this.textures.marble;
      mat.color.setHex(0x9bb8e8);
      mat.bumpScale = 0.28;
    }
    mat.needsUpdate = true;
  }

  setAutoRotate(on) {
    this.autoRotate = on;
    if (this.controls) this.controls.autoRotate = on;
    if (this.controls) this.controls.autoRotateSpeed = 0.7;
  }

  renderPlaces(filteredPlaces) {
    while (this.placeGroup.children.length) {
      const c = this.placeGroup.children[0];
      this.placeGroup.remove(c);
      if (c.geometry) c.geometry.dispose();
      if (c.material) c.material.dispose();
    }

    const located = filteredPlaces.filter((p) => p.lat != null && p.lng != null);
    this.visiblePlaces = located;
    if (!located.length) {
      this.instancedMesh = null;
      return;
    }

    const cylGeo = new THREE.CylinderGeometry(0.032, 0.048, 1, 8);
    cylGeo.translate(0, 0.5, 0);
    cylGeo.rotateX(Math.PI / 2);

    const mat = new THREE.MeshBasicMaterial({ color: 0xffffff });
    const mesh = new THREE.InstancedMesh(cylGeo, mat, located.length);
    const dummy = new THREE.Object3D();
    const color = new THREE.Color();
    const center = new THREE.Vector3(0, 0, 0);

    located.forEach((p, idx) => {
      const pos = latLngToVec3(p.lat, p.lng, R + 0.02);
      const height = 0.08 + Math.min(0.85, Math.log10(Math.max(1, p.vCount)) * 0.24);
      const girth = p.vCount > 80 ? 1.55 : p.cat === "structure" ? 1.35 : 0.95;
      dummy.position.copy(pos);
      dummy.lookAt(pos.clone().multiplyScalar(2));
      dummy.scale.set(girth, girth, height);
      dummy.updateMatrix();
      mesh.setMatrixAt(idx, dummy.matrix);

      const meta = CATEGORY_META[p.cat] || CATEGORY_META.other;
      color.set(meta.color);
      mesh.setColorAt(idx, color);
    });
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;

    this.instancedMesh = mesh;
    this.placeGroup.add(mesh);

    // Subtle beacon halo ring around Jerusalem
    const jer = located.find((p) => p.name === "Jerusalem");
    if (jer) {
      const jp = latLngToVec3(jer.lat, jer.lng, R + 0.05);
      const ringGeo = new THREE.RingGeometry(0.14, 0.21, 32);
      const ringMat = new THREE.MeshBasicMaterial({ color: 0xfbbf24, side: THREE.DoubleSide, transparent: true, opacity: 0.9 });
      const ring = new THREE.Mesh(ringGeo, ringMat);
      ring.position.copy(jp);
      ring.lookAt(jp.clone().multiplyScalar(2));
      this.placeGroup.add(ring);
    }
  }

  async setEra(eraId) {
    while (this.eraGroup.children.length) {
      const c = this.eraGroup.children[0];
      this.eraGroup.remove(c);
      if (c.geometry) c.geometry.dispose();
    }
    const era = ERAS.find((e) => e.id === eraId);
    if (!era || !era.file) return;

    let gj = this.eraCache.get(era.id);
    if (!gj) {
      try {
        const res = await fetch(era.file);
        gj = await res.json();
        this.eraCache.set(era.id, gj);
      } catch (_) {
        return;
      }
    }

    const palette = [0x7aa2f7, 0xbb9af7, 0x7dcfff, 0x4ade80, 0xfbbf24, 0xf97316, 0xfb7185];
    let idx = 0;
    for (const feat of gj.features || []) {
      const g = feat.geometry;
      if (!g) continue;
      const mat = new THREE.LineBasicMaterial({
        color: palette[idx++ % palette.length],
        transparent: true,
        opacity: 0.72,
      });
      const drawRing = (ring) => {
        if (!ring || ring.length < 2) return;
        const pts = ring.map(([lng, lat]) => latLngToVec3(lat, lng, R + 0.045));
        this.eraGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), mat));
      };
      if (g.type === "Polygon") g.coordinates.forEach(drawRing);
      else if (g.type === "MultiPolygon") g.coordinates.forEach((p) => p.forEach(drawRing));
    }
  }

  setJourney(journey) {
    while (this.journeyGroup.children.length) {
      const c = this.journeyGroup.children[0];
      this.journeyGroup.remove(c);
      if (c.geometry) c.geometry.dispose();
      if (c.material) c.material.dispose();
    }
    this.journeyPulses = [];
    if (!journey) return;

    const color = new THREE.Color(journey.color);
    const stopGeo = new THREE.SphereGeometry(0.11, 14, 14);
    const stopMat = new THREE.MeshBasicMaterial({ color });

    journey.stops.forEach((s, i) => {
      const p = latLngToVec3(s.lat, s.lng, R + 0.14);
      const pin = new THREE.Mesh(stopGeo, stopMat);
      pin.position.copy(p);
      this.journeyGroup.add(pin);

      if (i < journey.stops.length - 1) {
        const next = journey.stops[i + 1];
        const a = latLngToVec3(s.lat, s.lng, R + 0.08);
        const b = latLngToVec3(next.lat, next.lng, R + 0.08);
        const dist = a.distanceTo(b);
        const mid = a.clone().add(b).multiplyScalar(0.5).normalize().multiplyScalar(R + 0.35 + Math.min(2.6, dist * 0.25));
        const curve = new THREE.QuadraticBezierCurve3(a, mid, b);
        const arcGeo = new THREE.TubeGeometry(curve, 28, 0.035, 6, false);
        const arcMat = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.85 });
        this.journeyGroup.add(new THREE.Mesh(arcGeo, arcMat));

        const pulse = new THREE.Mesh(new THREE.SphereGeometry(0.085, 10, 10), new THREE.MeshBasicMaterial({ color: 0xffffff }));
        this.journeyGroup.add(pulse);
        this.journeyPulses.push({ curve, mesh: pulse, offset: i / journey.stops.length });
      }
    });

    // Fly toward midpoint of journey
    const midStop = journey.stops[Math.floor(journey.stops.length / 2)];
    this.flyToLatLng(midStop.lat, midStop.lng, 21);
  }

  flyToLatLng(lat, lng, dist = 17) {
    this.flyTarget = latLngToVec3(lat, lng, dist);
  }

  flyToPlace(p) {
    if (!p || p.lat == null || p.lng == null) return;
    this.flyToLatLng(p.lat, p.lng, 15.5);
  }

  onPointerMove(e) {
    if (!this.active || !this.instancedMesh) return;
    const rect = this.renderer.domElement.getBoundingClientRect();
    this.mouse.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    this.mouse.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;

    this.raycaster.setFromCamera(this.mouse, this.camera);
    const hits = this.raycaster.intersectObject(this.instancedMesh);
    if (hits.length > 0 && hits[0].instanceId != null) {
      const p = this.visiblePlaces[hits[0].instanceId];
      if (p) {
        const meta = CATEGORY_META[p.cat] || CATEGORY_META.other;
        this.tooltipEl.innerHTML = `<b>${p.name}</b><div style="font-size:10.5px;color:#94a3b8">${meta.label} · ${p.vCount} verses</div>`;
        this.tooltipEl.style.left = `${e.clientX - rect.left + 14}px`;
        this.tooltipEl.style.top = `${e.clientY - rect.top - 10}px`;
        this.tooltipEl.style.display = "block";
        this.renderer.domElement.style.cursor = "pointer";
        return;
      }
    }
    this.tooltipEl.style.display = "none";
    this.renderer.domElement.style.cursor = "grab";
  }

  onClick(e) {
    if (!this.active || !this.instancedMesh) return;
    const rect = this.renderer.domElement.getBoundingClientRect();
    this.mouse.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    this.mouse.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
    this.raycaster.setFromCamera(this.mouse, this.camera);
    const hits = this.raycaster.intersectObject(this.instancedMesh);
    if (hits.length > 0 && hits[0].instanceId != null) {
      const p = this.visiblePlaces[hits[0].instanceId];
      if (p && this.onSelectPlace) this.onSelectPlace(p);
    }
  }

  start() {
    this.active = true;
    this.resize();
    if (!this.animId) this.loop();
  }

  stop() {
    this.active = false;
  }

  loop(t = 0) {
    this.animId = requestAnimationFrame((ts) => this.loop(ts));
    if (!this.active) return;

    if (this.flyTarget) {
      this.camera.position.lerp(this.flyTarget, 0.06);
      if (this.camera.position.distanceTo(this.flyTarget) < 0.12) {
        this.flyTarget = null;
      }
    }

    // Animate glowing journey pulses along arcs
    const time = t * 0.00045;
    for (const jp of this.journeyPulses) {
      const u = (time + jp.offset) % 1;
      jp.curve.getPointAt(u, jp.mesh.position);
    }

    this.controls.update();
    this.renderer.render(this.scene, this.camera);
  }

  resize() {
    if (!this.renderer || !this.container) return;
    const w = this.container.clientWidth;
    const h = this.container.clientHeight;
    if (w < 10 || h < 10) return;
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
  }
}
