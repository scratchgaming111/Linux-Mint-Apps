// Interactive 3D Biblical Structures Studio (Three.js Procedural Architecture)
import * as THREE from "three";
import { OrbitControls } from "../vendor/three/OrbitControls.js";
import { STRUCTURES } from "./bible-data-extras.js";

// Procedural Canvas Texture Generators
function makeCanvasTex(size, drawFn, repeatX = 1, repeatY = 1) {
  const c = document.createElement("canvas");
  c.width = size;
  c.height = size;
  const ctx = c.getContext("2d");
  drawFn(ctx, size);
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(repeatX, repeatY);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function makeAshlarTexture(base = "#d8ccb2", line = "#8c7f66", rep = 2) {
  return makeCanvasTex(256, (ctx, s) => {
    ctx.fillStyle = base;
    ctx.fillRect(0, 0, s, s);
    // Subtle grain
    for (let i = 0; i < 650; i++) {
      ctx.fillStyle = `rgba(0,0,0,${Math.random() * 0.06})`;
      ctx.fillRect(Math.random() * s, Math.random() * s, 3, 2);
    }
    ctx.strokeStyle = line;
    ctx.lineWidth = 2;
    const rows = 8;
    const rh = s / rows;
    for (let r = 0; r < rows; r++) {
      const y = r * rh;
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(s, y); ctx.stroke();
      const offset = (r % 2) * (s / 6);
      for (let x = offset; x < s; x += s / 3) {
        ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x, y + rh); ctx.stroke();
      }
    }
  }, rep, rep);
}

function makeWoodTexture(base = "#6d4528", streak = "#4a2c17", rep = 2) {
  return makeCanvasTex(256, (ctx, s) => {
    ctx.fillStyle = base;
    ctx.fillRect(0, 0, s, s);
    for (let i = 0; i < 110; i++) {
      ctx.fillStyle = i % 2 ? streak : "rgba(255,210,160,0.06)";
      ctx.fillRect(0, Math.random() * s, s, 1 + Math.random() * 3);
    }
    ctx.strokeStyle = "#321c0d";
    ctx.lineWidth = 2;
    for (let y = 0; y < s; y += 32) {
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(s, y); ctx.stroke();
    }
  }, rep, rep);
}

function makeWovenCurtainTexture() {
  return makeCanvasTex(256, (ctx, s) => {
    const stripes = ["#1e40af", "#6d28d9", "#991b1b", "#e2e8f0"];
    const sw = s / 8;
    for (let i = 0; i < 8; i++) {
      ctx.fillStyle = stripes[i % stripes.length];
      ctx.fillRect(i * sw, 0, sw, s);
    }
    ctx.fillStyle = "rgba(251,191,36,0.22)";
    for (let y = 0; y < s; y += 28) {
      ctx.fillRect(0, y, s, 3);
    }
  }, 2, 1);
}

function makeBrickTexture() {
  return makeCanvasTex(256, (ctx, s) => {
    ctx.fillStyle = "#b98456";
    ctx.fillRect(0, 0, s, s);
    const rows = 12, cols = 6;
    const rh = s / rows, cw = s / cols;
    for (let r = 0; r < rows; r++) {
      for (let c = -1; c <= cols; c++) {
        const shade = (Math.random() - 0.5) * 28;
        ctx.fillStyle = `rgb(${182 + shade}, ${126 + shade * 0.7}, ${80 + shade * 0.5})`;
        const x = c * cw + (r % 2 ? cw / 2 : 0);
        ctx.fillRect(x + 1, r * rh + 1, cw - 2, rh - 2);
      }
    }
  }, 4, 2);
}

export class BiblicalStructures3D {
  constructor(container, hotspotLayer, { onSelectHotspot }) {
    this.container = container;
    this.hotspotLayer = hotspotLayer;
    this.onSelectHotspot = onSelectHotspot;

    this.scene = null;
    this.camera = null;
    this.renderer = null;
    this.controls = null;
    this.rootGroup = new THREE.Group();
    this.cutawayMeshes = [];
    this.flames = [];
    this.hotspotEls = [];

    this.currentStruct = null;
    this.cutaway = false;
    this.showHotspots = true;
    this.active = false;
    this.animId = null;

    this.ambient = null;
    this.sunLight = null;
    this.rimLight = null;
    this.flyTarget = null;
    this.flyLookAt = null;
    this.mats = {};
  }

  init() {
    const w = this.container.clientWidth || 900;
    const h = this.container.clientHeight || 600;

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color("#101420");
    this.scene.fog = new THREE.FogExp2("#101420", 0.0085);

    this.camera = new THREE.PerspectiveCamera(42, w / h, 0.2, 400);
    this.camera.position.set(34, 24, 42);

    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    this.renderer.setSize(w, h);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.08;
    this.container.appendChild(this.renderer.domElement);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.06;
    this.controls.maxPolarAngle = Math.PI * 0.495;
    this.controls.minDistance = 5;
    this.controls.maxDistance = 125;
    this.controls.addEventListener("start", () => {
      this.flyTarget = null;
      this.flyLookAt = null;
    });

    // Lighting rig
    this.ambient = new THREE.AmbientLight(0x8fa6d4, 0.6);
    this.sunLight = new THREE.DirectionalLight(0xffe8bd, 2.0);
    this.sunLight.position.set(32, 48, 36);
    this.sunLight.castShadow = true;
    this.sunLight.shadow.mapSize.set(2048, 2048);
    this.sunLight.shadow.camera.left = -45;
    this.sunLight.shadow.camera.right = 45;
    this.sunLight.shadow.camera.top = 45;
    this.sunLight.shadow.camera.bottom = -45;
    this.sunLight.shadow.camera.far = 160;
    this.sunLight.shadow.bias = -0.0005;

    this.rimLight = new THREE.DirectionalLight(0x7dcfff, 0.65);
    this.rimLight.position.set(-34, 20, -32);
    this.scene.add(this.ambient, this.sunLight, this.rimLight);

    // Subtle dark architectural ground disk + grid
    const floor = new THREE.Mesh(
      new THREE.CylinderGeometry(58, 58, 0.5, 64),
      new THREE.MeshStandardMaterial({ color: 0x161c2c, roughness: 0.92, metalness: 0.08 })
    );
    floor.position.y = -0.25;
    floor.receiveShadow = true;
    this.scene.add(floor);

    const grid = new THREE.GridHelper(96, 48, 0x2d3a5c, 0x1d253b);
    grid.position.y = 0.02;
    this.scene.add(grid);

    this.scene.add(this.rootGroup);
    this.initMaterials();
    window.addEventListener("resize", () => this.resize());

    // Load default structure (Solomon's Temple)
    this.loadStructure("solomon_temple");
  }

  initMaterials() {
    this.mats = {
      limestone: new THREE.MeshStandardMaterial({ map: makeAshlarTexture("#dfd3bb", "#9a8c70", 2), roughness: 0.78 }),
      limestoneWhite: new THREE.MeshStandardMaterial({ map: makeAshlarTexture("#eeeae0", "#b8b2a2", 3), roughness: 0.68 }),
      limestoneDark: new THREE.MeshStandardMaterial({ map: makeAshlarTexture("#8e826e", "#5b5244", 3), roughness: 0.85 }),
      gold: new THREE.MeshStandardMaterial({ color: 0xf4c44e, metalness: 0.88, roughness: 0.22, emissive: 0x3a2600, emissiveIntensity: 0.25 }),
      goldBright: new THREE.MeshStandardMaterial({ color: 0xffd76a, metalness: 0.92, roughness: 0.16, emissive: 0x5c3e00, emissiveIntensity: 0.4 }),
      bronze: new THREE.MeshStandardMaterial({ color: 0x9c6b3b, metalness: 0.78, roughness: 0.34 }),
      bronzeDark: new THREE.MeshStandardMaterial({ color: 0x5e3e22, metalness: 0.72, roughness: 0.4 }),
      cedar: new THREE.MeshStandardMaterial({ map: makeWoodTexture("#7a4424", "#4d2712", 2), roughness: 0.76 }),
      acacia: new THREE.MeshStandardMaterial({ map: makeWoodTexture("#946032", "#633b1a", 2), roughness: 0.72 }),
      gopher: new THREE.MeshStandardMaterial({ map: makeWoodTexture("#593a24", "#332012", 4), roughness: 0.82 }),
      brick: new THREE.MeshStandardMaterial({ map: makeBrickTexture(), roughness: 0.86 }),
      brickDark: new THREE.MeshStandardMaterial({ color: 0x7c5334, roughness: 0.9 }),
      linen: new THREE.MeshStandardMaterial({ color: 0xebe6d9, roughness: 0.9, side: THREE.DoubleSide }),
      veil: new THREE.MeshStandardMaterial({ map: makeWovenCurtainTexture(), roughness: 0.85, side: THREE.DoubleSide }),
      tentHide: new THREE.MeshStandardMaterial({ color: 0x4b3b30, roughness: 0.94, side: THREE.DoubleSide }),
      water: new THREE.MeshStandardMaterial({ color: 0x22a7e0, roughness: 0.12, metalness: 0.25, transparent: true, opacity: 0.82 }),
      flame: new THREE.MeshBasicMaterial({ color: 0xffae33 }),
      lapis: new THREE.MeshStandardMaterial({ color: 0x1e40af, metalness: 0.2, roughness: 0.35, emissive: 0x0a1c5e, emissiveIntensity: 0.45 }),
      pearl: new THREE.MeshStandardMaterial({ color: 0xf4f0ff, metalness: 0.35, roughness: 0.15, emissive: 0x6b7280, emissiveIntensity: 0.25 }),
      sandGround: new THREE.MeshStandardMaterial({ color: 0x5c4c38, roughness: 0.95 }),
    };
  }

  addBox(parent, w, h, d, mat, x = 0, y = 0, z = 0, isCutaway = false) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
    m.position.set(x, y, z);
    m.castShadow = true;
    m.receiveShadow = true;
    parent.add(m);
    if (isCutaway) this.cutawayMeshes.push(m);
    return m;
  }

  addCyl(parent, rt, rb, h, seg, mat, x = 0, y = 0, z = 0, isCutaway = false) {
    const m = new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, h, seg), mat);
    m.position.set(x, y, z);
    m.castShadow = true;
    m.receiveShadow = true;
    parent.add(m);
    if (isCutaway) this.cutawayMeshes.push(m);
    return m;
  }

  addFlame(parent, x, y, z, scale = 1, lightColor = 0xff9d3b, intensity = 3.2) {
    const f = new THREE.Mesh(new THREE.ConeGeometry(0.32 * scale, 0.95 * scale, 8), this.mats.flame);
    f.position.set(x, y, z);
    parent.add(f);
    const l = new THREE.PointLight(lightColor, intensity, 14 * scale, 2);
    l.position.set(x, y + 0.4 * scale, z);
    parent.add(l);
    this.flames.push({ mesh: f, light: l, baseY: y, baseScale: scale, baseInt: intensity, phase: Math.random() * 10 });
  }

  clearRoot() {
    while (this.rootGroup.children.length) {
      this.rootGroup.remove(this.rootGroup.children[0]);
    }
    this.cutawayMeshes = [];
    this.flames = [];
    this.hotspotLayer.innerHTML = "";
    this.hotspotEls = [];
  }

  loadStructure(id) {
    const spec = STRUCTURES.find((s) => s.id === id);
    if (!spec) return;
    this.currentStruct = spec;
    this.clearRoot();

    const builders = {
      solomon_temple: () => this.buildSolomonTemple(),
      tabernacle:     () => this.buildTabernacle(),
      noahs_ark:      () => this.buildNoahsArk(),
      herod_temple:   () => this.buildHerodTemple(),
      babel:          () => this.buildTowerOfBabel(),
      ark_covenant:   () => this.buildArkOfCovenant(),
      ezekiel_temple: () => this.buildEzekielTemple(),
      new_jerusalem:  () => this.buildNewJerusalem(),
      menorah:        () => this.buildMenorah(),
    };
    const camPresets = {
      solomon_temple: [[32, 22, 42], [0, 5, 4]],
      tabernacle:     [[34, 21, 34], [0, 2, 0]],
      noahs_ark:      [[28, 16, 40], [0, 3, 0]],
      herod_temple:   [[46, 30, 48], [0, 4, 0]],
      babel:          [[38, 28, 42], [0, 9, 0]],
      ark_covenant:   [[8.5, 5.8, 10], [0, 2.3, 0]],
      ezekiel_temple: [[48, 32, 50], [0, 2, 0]],
      new_jerusalem:  [[44, 30, 46], [0, 10, 0]],
      menorah:        [[0, 6.2, 16], [0, 4.6, 0]],
    };

    if (builders[id]) builders[id]();
    this.applyCutaway();

    // Build projected hotspot buttons
    spec.hotspots.forEach((hs) => {
      const btn = document.createElement("button");
      btn.className = "hotspot-pin";
      btn.innerHTML = `<span class="hotspot-num">${hs.num}</span><span>${hs.title}</span>`;
      btn.addEventListener("click", () => {
        if (this.onSelectHotspot) this.onSelectHotspot(hs);
        this.flyTo(new THREE.Vector3(...hs.pos).add(new THREE.Vector3(8, 6, 12)), new THREE.Vector3(...hs.pos));
      });
      this.hotspotLayer.appendChild(btn);
      this.hotspotEls.push({ el: btn, pos: new THREE.Vector3(...hs.pos) });
    });
    this.hotspotLayer.style.display = this.showHotspots ? "block" : "none";

    const [cp, tgt] = camPresets[id] || [[30, 20, 35], [0, 4, 0]];
    this.flyTo(new THREE.Vector3(...cp), new THREE.Vector3(...tgt));
  }

  // 1. SOLOMON'S TEMPLE (1 Kings 6–7)
  buildSolomonTemple() {
    const g = this.rootGroup;
    // Paved limestone courtyard platform
    this.addBox(g, 38, 1.0, 56, this.mats.limestoneDark, 0, 0.5, 6);
    // Sanctuary elevated plinth
    this.addBox(g, 18, 1.8, 34, this.mats.limestone, 0, 1.4, 0);
    // Front entrance steps (10 steps)
    for (let i = 0; i < 6; i++) {
      this.addBox(g, 9, 0.3, 0.6, this.mats.limestoneWhite, 0, 1.05 + i * 0.25, 16.5 - i * 0.5);
    }

    // Main Sanctuary Walls (20 x 60 x 30 cubits -> scaled 10 x 28 x 13)
    const wallY = 8.4;
    this.addBox(g, 1.0, 12.2, 26, this.mats.limestone, -5.5, wallY, 0); // West/North side
    this.addBox(g, 1.0, 12.2, 26, this.mats.limestone, 5.5, wallY, 0, true); // East/South side (cutaway)
    this.addBox(g, 12.0, 12.2, 1.0, this.mats.limestone, 0, wallY, -13); // Back wall
    // Roof (cutaway!)
    this.addBox(g, 12.6, 0.9, 27.6, this.mats.cedar, 0, 14.8, 0, true);
    // Golden parapet edge
    this.addBox(g, 12.8, 0.45, 0.45, this.mats.gold, 0, 15.4, 13.5, true);
    this.addBox(g, 12.8, 0.45, 0.45, this.mats.gold, 0, 15.4, -13.5, true);

    // Front Porch (Ulam) facade
    this.addBox(g, 4.0, 13.5, 1.4, this.mats.limestone, -4.0, 9.0, 13.0);
    this.addBox(g, 4.0, 13.5, 1.4, this.mats.limestone, 4.0, 9.0, 13.0);
    this.addBox(g, 12.2, 3.8, 1.6, this.mats.limestone, 0, 13.8, 13.0);
    // Open golden doors
    this.addBox(g, 2.0, 8.2, 0.25, this.mats.gold, -1.6, 6.4, 12.4, true);
    this.addBox(g, 2.0, 8.2, 0.25, this.mats.gold, 1.6, 6.4, 12.4, true);

    // Boaz & Jachin bronze pillars
    for (const sx of [-3.3, 3.3]) {
      this.addCyl(g, 0.72, 0.82, 9.2, 18, this.mats.bronze, sx, 6.8, 15.6);
      this.addCyl(g, 1.25, 0.75, 1.9, 16, this.mats.bronze, sx, 12.0, 15.6);
      this.addCyl(g, 1.05, 1.05, 0.5, 16, this.mats.gold, sx, 13.0, 15.6);
    }

    // 3-Story Side Chambers surrounding sanctuary
    for (let lvl = 0; lvl < 3; lvl++) {
      const w = 2.6 + lvl * 0.4;
      const y = 3.8 + lvl * 3.1;
      this.addBox(g, w, 2.8, 24, this.mats.limestoneDark, -7.2 - lvl * 0.2, y, -1.0);
      this.addBox(g, w, 2.8, 24, this.mats.limestoneDark, 7.2 + lvl * 0.2, y, -1.0, true);
    }
    this.addBox(g, 16.4, 8.8, 2.6, this.mats.limestoneDark, 0, 6.5, -14.6);

    // INTERIOR (Revealed in Cutaway!)
    // Golden floor
    this.addBox(g, 10.2, 0.3, 25, this.mats.gold, 0, 2.45, 0);
    // Raised Debir (Most Holy Place) platform & Ark
    this.addBox(g, 10.0, 1.6, 9.2, this.mats.gold, 0, 3.2, -8.2);
    // Partition wall / veil between Holy Place & Debir
    this.addBox(g, 10.0, 10.5, 0.4, this.mats.veil, 0, 8.2, -3.5, true);
    // Ark of the Covenant inside Debir
    this.addBox(g, 2.4, 1.4, 1.5, this.mats.goldBright, 0, 4.7, -8.5);
    // Giant Cherubim wings inside Debir
    for (const sx of [-2.4, 2.4]) {
      this.addBox(g, 0.9, 5.2, 0.9, this.mats.goldBright, sx, 6.4, -8.8);
      this.addBox(g, 4.2, 0.5, 1.1, this.mats.goldBright, sx * 0.55, 8.6, -8.8);
    }
    // Shekinah glow inside Debir
    const shek = new THREE.PointLight(0xffd97d, 5.5, 18, 1.6);
    shek.position.set(0, 8.2, -8.2);
    g.add(shek);

    // 10 Golden Lampstands inside Holy Place
    for (let i = 0; i < 5; i++) {
      for (const sx of [-3.6, 3.6]) {
        this.addCyl(g, 0.14, 0.32, 2.2, 8, this.mats.goldBright, sx, 3.6, -1.0 + i * 2.5);
        this.addFlame(g, sx, 4.85, -1.0 + i * 2.5, 0.35, 0xffc660, 1.0);
      }
    }
    // Altar of Incense
    this.addBox(g, 1.1, 1.8, 1.1, this.mats.goldBright, 0, 3.5, -2.1);

    // Molten Sea (east-south) on 12 Bronze Oxen
    this.addCyl(g, 3.6, 2.8, 1.9, 28, this.mats.bronze, 9.5, 3.2, 22.5);
    this.addCyl(g, 3.25, 3.25, 0.25, 28, this.mats.water, 9.5, 4.1, 22.5);
    for (let i = 0; i < 12; i++) {
      const ang = (i / 12) * Math.PI * 2;
      this.addBox(g, 0.55, 1.1, 1.1, this.mats.bronzeDark, 9.5 + Math.cos(ang) * 2.5, 1.6, 22.5 + Math.sin(ang) * 2.5);
    }

    // Great Bronze Altar
    this.addBox(g, 7.6, 3.0, 7.6, this.mats.bronzeDark, 0, 2.5, 25.5);
    this.addBox(g, 8.2, 0.4, 8.2, this.mats.bronze, 0, 4.1, 25.5);
    for (const [hx, hz] of [[-3.7,-3.7],[3.7,-3.7],[-3.7,3.7],[3.7,3.7]]) {
      this.addCyl(g, 0.1, 0.4, 0.9, 6, this.mats.bronze, hx, 4.6, 25.5 + hz);
    }
    this.addFlame(g, 0, 4.8, 25.5, 1.4, 0xff8022, 4.5);

    // Side bronze lavers (5 per side)
    for (let i = 0; i < 5; i++) {
      for (const sx of [-13.5, 13.5]) {
        this.addBox(g, 1.4, 1.2, 1.4, this.mats.bronze, sx, 1.6, 4 + i * 4.5);
        this.addCyl(g, 0.85, 0.55, 0.8, 12, this.mats.bronze, sx, 2.5, 4 + i * 4.5);
      }
    }
  }

  // 2. THE TABERNACLE (Exodus 25–27, 36–40)
  buildTabernacle() {
    const g = this.rootGroup;
    this.addBox(g, 32, 0.3, 52, this.mats.sandGround, 0, 0.15, 0);

    // Outer Courtyard Linen Fence (100×50 cubits -> 46×24)
    const cw = 24, cd = 46, fh = 3.2;
    this.addBox(g, cw, fh, 0.25, this.mats.linen, 0, fh / 2, -cd / 2); // West
    this.addBox(g, 0.25, fh, cd, this.mats.linen, -cw / 2, fh / 2, 0); // North
    this.addBox(g, 0.25, fh, cd, this.mats.linen, cw / 2, fh / 2, 0, true); // South cutaway
    // East front flanking linen + colorful 20-cubit East Gate veil
    this.addBox(g, 7.2, fh, 0.25, this.mats.linen, -8.4, fh / 2, cd / 2);
    this.addBox(g, 7.2, fh, 0.25, this.mats.linen, 8.4, fh / 2, cd / 2);
    this.addBox(g, 9.6, fh + 0.1, 0.28, this.mats.veil, 0, fh / 2, cd / 2);

    // Courtyard silver-capped poles
    for (let x = -cw / 2; x <= cw / 2; x += 4) {
      this.addCyl(g, 0.12, 0.12, fh + 0.35, 8, this.mats.bronze, x, (fh + 0.35) / 2, -cd / 2);
      this.addCyl(g, 0.12, 0.12, fh + 0.35, 8, this.mats.bronze, x, (fh + 0.35) / 2, cd / 2);
    }
    for (let z = -cd / 2; z <= cd / 2; z += 4.6) {
      this.addCyl(g, 0.12, 0.12, fh + 0.35, 8, this.mats.bronze, -cw / 2, (fh + 0.35) / 2, z);
      this.addCyl(g, 0.12, 0.12, fh + 0.35, 8, this.mats.bronze, cw / 2, (fh + 0.35) / 2, z, true);
    }

    // Bronze Altar
    this.addBox(g, 4.0, 2.1, 4.0, this.mats.bronzeDark, 0, 1.2, 12.0);
    this.addFlame(g, 0, 2.8, 12.0, 1.0, 0xff8b2b, 3.8);

    // Bronze Laver
    this.addCyl(g, 1.5, 0.85, 0.9, 18, this.mats.bronze, 0, 1.4, 4.5);
    this.addCyl(g, 1.32, 1.32, 0.12, 18, this.mats.water, 0, 1.85, 4.5);

    // Tent of Meeting (30×10×10 cubits -> 6.8×16×5.8)
    const tx = 6.8, tz = 16.0, th = 5.4;
    this.addBox(g, 0.4, th, tz, this.mats.gold, -tx / 2, th / 2 + 0.3, -7.2);
    this.addBox(g, 0.4, th, tz, this.mats.gold, tx / 2, th / 2 + 0.3, -7.2, true);
    this.addBox(g, tx, th, 0.4, this.mats.gold, 0, th / 2 + 0.3, -15.2);
    // Layered tent roof cover (cutaway!)
    this.addBox(g, tx + 1.0, 0.45, tz + 1.0, this.mats.tentHide, 0, th + 0.55, -7.2, true);
    this.addBox(g, tx + 0.4, 0.35, tz + 0.4, this.mats.veil, 0, th + 0.25, -7.2, true);
    // Front embroidered entrance screen
    this.addBox(g, tx, th, 0.25, this.mats.veil, 0, th / 2 + 0.3, 0.8, true);

    // Inner Veil dividing Holy & Most Holy Place
    this.addBox(g, tx - 0.5, th - 0.2, 0.25, this.mats.veil, 0, th / 2 + 0.2, -9.2, true);

    // Inside furnishings: Ark of Covenant, Menorah, Table of Showbread, Altar of Incense
    this.addBox(g, 1.8, 1.1, 1.1, this.mats.goldBright, 0, 0.85, -11.8);
    const shek = new THREE.PointLight(0xffdf80, 5.0, 14, 1.8);
    shek.position.set(0, 3.6, -11.8);
    g.add(shek);
    // Table of Showbread (north)
    this.addBox(g, 1.6, 1.0, 0.9, this.mats.gold, -2.0, 0.8, -5.0);
    // Menorah (south)
    this.addCyl(g, 0.12, 0.25, 1.8, 8, this.mats.goldBright, 2.0, 1.2, -5.0);
    this.addFlame(g, 2.0, 2.3, -5.0, 0.38, 0xffc450, 1.4);
    // Altar of Incense
    this.addBox(g, 0.9, 1.3, 0.9, this.mats.goldBright, 0, 0.95, -8.2);
  }

  // 3. NOAH'S ARK (Genesis 6:14–16 — 300×50×30 cubits!)
  buildNoahsArk() {
    const g = this.rootGroup;
    const len = 46, wid = 8.4, ht = 5.4;

    // Lower deck slab
    this.addBox(g, wid, 0.5, len, this.mats.gopher, 0, 0.6, 0);
    // Second & Third interior decks (revealed in cutaway!)
    this.addBox(g, wid - 0.8, 0.3, len - 2.0, this.mats.cedar, 0, 2.4, 0);
    this.addBox(g, wid - 0.8, 0.3, len - 2.0, this.mats.cedar, 0, 4.1, 0);

    // Central spine & stall partitions (qinnim)
    this.addBox(g, 0.4, ht - 0.8, len - 4.0, this.mats.acacia, 0, 3.0, 0);
    for (let z = -18; z <= 18; z += 6) {
      this.addBox(g, wid - 1.2, 1.5, 0.25, this.mats.acacia, 0, 1.5, z);
      this.addBox(g, wid - 1.2, 1.5, 0.25, this.mats.acacia, 0, 3.25, z);
    }

    // Outer pitch-sealed hull walls
    this.addBox(g, 0.55, ht, len, this.mats.gopher, -wid / 2, ht / 2 + 0.3, 0);
    this.addBox(g, 0.55, ht, len, this.mats.gopher, wid / 2, ht / 2 + 0.3, 0, true); // Side cutaway
    this.addBox(g, wid, ht, 0.6, this.mats.gopher, 0, ht / 2 + 0.3, -len / 2);
    this.addBox(g, wid, ht, 0.6, this.mats.gopher, 0, ht / 2 + 0.3, len / 2);

    // Side entrance door & ramp
    this.addBox(g, 0.7, 2.8, 2.4, this.mats.acacia, wid / 2 + 0.1, 2.2, 4.8, true);
    const ramp = this.addBox(g, 6.2, 0.3, 2.4, this.mats.acacia, wid / 2 + 2.8, 1.0, 4.8, true);
    ramp.rotation.z = -0.3;

    // Pitched Roof with 1-cubit raised ventilation clerestory skylight
    const roofL = this.addBox(g, wid * 0.56, 0.4, len + 0.6, this.mats.gopher, -wid * 0.26, ht + 0.9, 0, true);
    roofL.rotation.z = 0.24;
    const roofR = this.addBox(g, wid * 0.56, 0.4, len + 0.6, this.mats.gopher, wid * 0.26, ht + 0.9, 0, true);
    roofR.rotation.z = -0.24;
    // Raised skylight cap
    this.addBox(g, 1.6, 0.35, len + 0.2, this.mats.gold, 0, ht + 1.9, 0, true);
    this.addBox(g, 0.2, 0.45, len, this.mats.cedar, -0.65, ht + 1.6, 0, true);
    this.addBox(g, 0.2, 0.45, len, this.mats.cedar, 0.65, ht + 1.6, 0, true);
  }

  // 4. HEROD'S SECOND TEMPLE MOUNT COMPLEX
  buildHerodTemple() {
    const g = this.rootGroup;
    // Massive Herodian Retaining Platform
    this.addBox(g, 46, 2.4, 52, this.mats.limestone, 0, 1.2, 0);
    // Royal Stoa along Southern Edge
    this.addBox(g, 44, 4.2, 6.5, this.mats.limestoneWhite, 0, 4.5, 22.0);
    for (let x = -20; x <= 20; x += 3.3) {
      this.addCyl(g, 0.35, 0.35, 4.0, 10, this.mats.limestoneWhite, x, 4.4, 18.4);
    }
    // Solomon's Colonnade (Eastern wall portico)
    this.addBox(g, 3.8, 3.4, 40, this.mats.limestoneWhite, 21.0, 4.1, -2);
    // Western & Northern colonnades
    this.addBox(g, 3.2, 3.2, 40, this.mats.limestone, -21.0, 4.0, -2);
    this.addBox(g, 45, 3.2, 3.5, this.mats.limestone, 0, 4.0, -24.0);

    // Antonia Fortress (NW Corner)
    this.addBox(g, 11, 7.5, 10, this.mats.limestoneDark, -17.5, 6.1, -20.5);
    for (const [tx, tz] of [[-22.5,-25],[-12.5,-25],[-22.5,-16],[-12.5,-16]]) {
      this.addBox(g, 2.8, 10.5, 2.8, this.mats.limestoneDark, tx, 7.5, tz);
    }

    // Inner Court of Women & Soreq Enclosure
    this.addBox(g, 20, 2.8, 22, this.mats.limestoneWhite, 0, 3.6, 1.5);
    this.addBox(g, 17, 3.0, 19, this.mats.limestone, 0, 3.8, 1.5);
    // Towering White Marble & Gold Sanctuary (100 cubits!)
    this.addBox(g, 12.5, 11.5, 4.2, this.mats.limestoneWhite, 0, 10.2, 4.5);
    this.addBox(g, 12.8, 1.0, 4.4, this.mats.goldBright, 0, 16.0, 4.5);
    this.addBox(g, 8.8, 10.5, 11.0, this.mats.limestoneWhite, 0, 9.6, -2.5, true);
    this.addBox(g, 9.0, 0.8, 11.2, this.mats.gold, 0, 15.0, -2.5, true);
    // Golden arched doorway on facade
    this.addBox(g, 3.4, 7.2, 0.5, this.mats.goldBright, 0, 8.5, 6.6);
  }

  // 5. TOWER OF BABEL (Stepped Mesopotamian Ziggurat)
  buildTowerOfBabel() {
    const g = this.rootGroup;
    const tiers = [
      { w: 30, h: 4.8 },
      { w: 24, h: 3.4 },
      { w: 19, h: 3.0 },
      { w: 15, h: 2.6 },
      { w: 11.5, h: 2.4 },
      { w: 8.5, h: 2.2 },
    ];
    let y = 0;
    tiers.forEach((t, i) => {
      const mat = i % 2 === 0 ? this.mats.brick : this.mats.brickDark;
      this.addBox(g, t.w, t.h, t.w, mat, 0, y + t.h / 2, 0);
      y += t.h;
    });
    // Summit lapis-blue sanctuary
    this.addBox(g, 5.8, 3.4, 5.8, this.mats.lapis, 0, y + 1.7, 0);
    this.addBox(g, 6.2, 0.5, 6.2, this.mats.gold, 0, y + 3.5, 0);
    this.addFlame(g, 0, y + 4.3, 0, 0.9, 0x7dcfff, 3.5);

    // Grand triple axial stairways on front
    const central = this.addBox(g, 3.2, 1.0, 15.5, this.mats.brick, 0, 4.2, 18.0);
    central.rotation.x = 0.56;
    const sideL = this.addBox(g, 2.2, 0.8, 12.0, this.mats.brick, -8.5, 2.6, 15.2);
    sideL.rotation.z = 0.36;
    const sideR = this.addBox(g, 2.2, 0.8, 12.0, this.mats.brick, 8.5, 2.6, 15.2);
    sideR.rotation.z = -0.36;
  }

  // 6. ARK OF THE COVENANT & MERCY SEAT (Exod 25:10–22)
  buildArkOfCovenant() {
    const g = this.rootGroup;
    // Subtle dark pedestal
    this.addBox(g, 7.2, 0.35, 5.2, this.mats.limestoneDark, 0, 0.17, 0);

    // Gold-overlaid Acacia chest (2.5 × 1.5 × 1.5 cubits)
    this.addBox(g, 5.0, 2.8, 3.0, this.mats.gold, 0, 1.75, 0, true);
    // Inner contents revealed on cutaway: Stone Tablets!
    this.addBox(g, 3.8, 0.25, 2.2, this.mats.acacia, 0, 0.65, 0);
    this.addBox(g, 0.75, 1.25, 0.22, this.mats.limestoneWhite, -0.55, 1.5, 0);
    this.addBox(g, 0.75, 1.25, 0.22, this.mats.limestoneWhite, 0.55, 1.5, 0);
    // Golden crown molding around rim
    this.addBox(g, 5.35, 0.32, 3.35, this.mats.goldBright, 0, 3.18, 0);

    // Carrying poles & 4 cast gold rings
    for (const sz of [-1.72, 1.72]) {
      const pole = this.addCyl(g, 0.18, 0.18, 9.6, 14, this.mats.goldBright, 0, 1.15, sz);
      pole.rotation.z = Math.PI / 2;
      for (const sx of [-2.3, 2.3]) {
        const ring = new THREE.Mesh(new THREE.TorusGeometry(0.28, 0.08, 10, 18), this.mats.goldBright);
        ring.position.set(sx, 1.15, sz);
        ring.rotation.y = Math.PI / 2;
        g.add(ring);
      }
    }

    // Two facing Cherubim with sweeping wings
    for (const sx of [-1.85, 1.85]) {
      // Body & kneeling form
      this.addCyl(g, 0.36, 0.55, 1.8, 12, this.mats.goldBright, sx, 4.15, 0);
      const head = new THREE.Mesh(new THREE.SphereGeometry(0.36, 16, 14), this.mats.goldBright);
      head.position.set(sx, 5.25, 0);
      head.castShadow = true;
      g.add(head);
      // Outstretched arched wing toward center
      const wing = this.addBox(g, 2.1, 0.22, 1.4, this.mats.goldBright, sx * 0.48, 5.55, 0);
      wing.rotation.z = sx > 0 ? 0.32 : -0.32;
    }

    // Radiant Shekinah light between the cherubim
    const glow = new THREE.PointLight(0xffde70, 5.2, 16, 1.6);
    glow.position.set(0, 4.8, 0);
    g.add(glow);
  }

  // 7. EZEKIEL'S VISIONARY TEMPLE (Ezek 40–42; 47)
  buildEzekielTemple() {
    const g = this.rootGroup;
    // Outer 500×500 cubit sacred square precinct
    this.addBox(g, 46, 0.8, 46, this.mats.limestoneDark, 0, 0.4, 0);
    // Outer perimeter walls
    this.addBox(g, 46, 2.8, 1.2, this.mats.limestoneWhite, 0, 2.0, -22.5);
    this.addBox(g, 46, 2.8, 1.2, this.mats.limestoneWhite, 0, 2.0, 22.5);
    this.addBox(g, 1.2, 2.8, 46, this.mats.limestoneWhite, -22.5, 2.0, 0);
    this.addBox(g, 1.2, 2.8, 46, this.mats.limestoneWhite, 22.5, 2.0, 0);

    // Three monumental six-chambered gates (North, East, South)
    const addGate = (x, z, rotY) => {
      const gg = new THREE.Group();
      gg.position.set(x, 0.8, z);
      gg.rotation.y = rotY;
      this.addBox(gg, 6.2, 4.8, 8.2, this.mats.limestoneWhite, 0, 2.4, 0);
      this.addBox(gg, 2.2, 3.8, 8.6, this.mats.limestoneDark, 0, 1.9, 0);
      g.add(gg);
    };
    addGate(0, 21.5, 0);
    addGate(21.5, 0, Math.PI / 2);
    addGate(-21.5, 0, Math.PI / 2);

    // Elevated Inner Court & Sanctuary
    this.addBox(g, 24, 1.4, 24, this.mats.limestone, 0, 1.3, -2);
    this.addBox(g, 11, 8.4, 16, this.mats.limestoneWhite, 0, 5.8, -5.5, true);
    this.addBox(g, 11.4, 0.7, 16.4, this.mats.gold, 0, 10.1, -5.5, true);
    // Golden Altar in Inner Court
    this.addBox(g, 3.4, 2.2, 3.4, this.mats.bronzeDark, 0, 2.8, 5.5);
    this.addFlame(g, 0, 4.4, 5.5, 0.8, 0xff922e, 3.2);

    // Living River flowing eastward from under the threshold (Ezekiel 47)
    this.addBox(g, 2.4, 0.25, 28, this.mats.water, 4.5, 0.9, 10);
  }

  // 8. THE NEW JERUSALEM (Revelation 21–22)
  buildNewJerusalem() {
    const g = this.rootGroup;
    const gemColors = [
      0x22c55e, 0x2563eb, 0x38bdf8, 0x10b981, 0xf97316, 0xef4444,
      0xeab308, 0x06b6d4, 0xfbbf24, 0x84cc16, 0x6366f1, 0xa855f7,
    ];
    // 12 Stacked Jeweled Foundations
    gemColors.forEach((col, i) => {
      const m = new THREE.MeshStandardMaterial({ color: col, roughness: 0.2, metalness: 0.35, emissive: col, emissiveIntensity: 0.22 });
      this.addBox(g, 28, 0.28, 28, m, 0, 0.14 + i * 0.28, 0);
    });

    // Radiant Jasper Wall + 12 Pearl Gates (3 per side)
    const wallH = 3.2;
    this.addBox(g, 27.6, wallH, 0.8, this.mats.pearl, 0, 3.4 + wallH / 2, 13.6, true);
    this.addBox(g, 27.6, wallH, 0.8, this.mats.pearl, 0, 3.4 + wallH / 2, -13.6);
    this.addBox(g, 0.8, wallH, 27.6, this.mats.pearl, -13.6, 3.4 + wallH / 2, 0);
    this.addBox(g, 0.8, wallH, 27.6, this.mats.pearl, 13.6, 3.4 + wallH / 2, 0, true);

    for (const off of [-7, 0, 7]) {
      const sGeo = new THREE.SphereGeometry(1.05, 16, 14);
      for (const [gx, gz] of [[off, 14.0], [off, -14.0], [14.0, off], [-14.0, off]]) {
        const pearl = new THREE.Mesh(sGeo, this.mats.pearl);
        pearl.position.set(gx, 4.9, gz);
        g.add(pearl);
      }
    }

    // Colossal Golden Translucent City Cube
    const cubeMat = new THREE.MeshPhysicalMaterial({
      color: 0xffd76a,
      metalness: 0.65,
      roughness: 0.15,
      transparent: true,
      opacity: 0.42,
      emissive: 0x8a5b00,
      emissiveIntensity: 0.35,
    });
    const cube = new THREE.Mesh(new THREE.BoxGeometry(19, 19, 19), cubeMat);
    cube.position.set(0, 13.0, 0);
    g.add(cube);
    this.cutawayMeshes.push(cube);

    // Wireframe crisp golden ribs on cube
    const edges = new THREE.LineSegments(
      new THREE.EdgesGeometry(new THREE.BoxGeometry(19.05, 19.05, 19.05)),
      new THREE.LineBasicMaterial({ color: 0xffe484 })
    );
    edges.position.set(0, 13.0, 0);
    g.add(edges);

    // Central Throne, River of Life & Tree of Life
    this.addBox(g, 3.2, 2.2, 3.2, this.mats.goldBright, 0, 4.6, 0);
    this.addBox(g, 2.2, 0.25, 13.4, this.mats.water, 0, 3.55, 6.7);
    const treeGlow = new THREE.PointLight(0xffea94, 7.5, 42, 1.4);
    treeGlow.position.set(0, 14.0, 0);
    g.add(treeGlow);
  }

  // 9. GOLDEN LAMPSTAND / MENORAH (Exodus 25:31–40)
  buildMenorah() {
    const g = this.rootGroup;
    // Stepped solid gold base
    this.addCyl(g, 1.2, 2.2, 0.65, 24, this.mats.goldBright, 0, 0.32, 0);
    this.addCyl(g, 0.65, 1.2, 0.75, 24, this.mats.goldBright, 0, 1.0, 0);
    // Central shaft with floral buds/calyxes
    this.addCyl(g, 0.22, 0.34, 7.2, 18, this.mats.goldBright, 0, 4.6, 0);
    for (const by of [2.2, 3.6, 5.0, 6.6]) {
      const bud = new THREE.Mesh(new THREE.SphereGeometry(0.42, 14, 12), this.mats.goldBright);
      bud.scale.set(1, 0.75, 1);
      bud.position.set(0, by, 0);
      g.add(bud);
    }
    this.addFlame(g, 0, 8.75, 0, 0.58, 0xffc655, 2.5);

    // Three pairs of graceful curving almond-blossom arms
    [
      { rx: 1.5, y0: 5.0, h: 3.1 },
      { rx: 2.9, y0: 3.6, h: 4.5 },
      { rx: 4.3, y0: 2.2, h: 5.9 },
    ].forEach((b) => {
      for (const side of [-1, 1]) {
        const curve = new THREE.CubicBezierCurve3(
          new THREE.Vector3(0, b.y0, 0),
          new THREE.Vector3(side * b.rx, b.y0, 0),
          new THREE.Vector3(side * b.rx, b.y0 + 1.8, 0),
          new THREE.Vector3(side * b.rx, b.y0 + b.h, 0)
        );
        const tube = new THREE.Mesh(new THREE.TubeGeometry(curve, 24, 0.16, 12, false), this.mats.goldBright);
        tube.castShadow = true;
        g.add(tube);
        // Lamp cup at top
        this.addCyl(g, 0.34, 0.2, 0.45, 14, this.mats.goldBright, side * b.rx, b.y0 + b.h + 0.1, 0);
        this.addFlame(g, side * b.rx, b.y0 + b.h + 0.65, 0, 0.5, 0xffc655, 1.8);
      }
    });
  }

  setCutaway(on) {
    this.cutaway = on;
    this.applyCutaway();
  }

  applyCutaway() {
    this.cutawayMeshes.forEach((m) => {
      m.visible = !this.cutaway;
    });
  }

  setHotspotsVisible(on) {
    this.showHotspots = on;
    this.hotspotLayer.style.display = on ? "block" : "none";
  }

  setMood(mood) {
    if (mood === "dawn") {
      this.scene.background.set("#191728");
      this.scene.fog.color.set("#191728");
      this.ambient.color.set("#a688d4"); this.ambient.intensity = 0.55;
      this.sunLight.color.set("#ffaf7a"); this.sunLight.intensity = 1.9;
      this.sunLight.position.set(42, 18, 28);
    } else if (mood === "noon") {
      this.scene.background.set("#152033");
      this.scene.fog.color.set("#152033");
      this.ambient.color.set("#c8daf5"); this.ambient.intensity = 0.85;
      this.sunLight.color.set("#fff7ea"); this.sunLight.intensity = 2.4;
      this.sunLight.position.set(16, 60, 26);
    } else if (mood === "night") {
      this.scene.background.set("#0a0d16");
      this.scene.fog.color.set("#0a0d16");
      this.ambient.color.set("#445588"); this.ambient.intensity = 0.35;
      this.sunLight.color.set("#7aa2f7"); this.sunLight.intensity = 0.7;
      this.sunLight.position.set(-28, 32, -26);
    } else {
      // golden hour (default)
      this.scene.background.set("#101420");
      this.scene.fog.color.set("#101420");
      this.ambient.color.set("#8fa6d4"); this.ambient.intensity = 0.6;
      this.sunLight.color.set("#ffe8bd"); this.sunLight.intensity = 2.0;
      this.sunLight.position.set(32, 48, 36);
    }
  }

  setCameraPreset(preset) {
    if (preset === "overview") this.flyTo(new THREE.Vector3(32, 22, 42), new THREE.Vector3(0, 4, 0));
    else if (preset === "front") this.flyTo(new THREE.Vector3(0, 12, 42), new THREE.Vector3(0, 4, 0));
    else if (preset === "top") this.flyTo(new THREE.Vector3(0, 56, 8), new THREE.Vector3(0, 0, 0));
    else if (preset === "side") this.flyTo(new THREE.Vector3(44, 14, 0), new THREE.Vector3(0, 4, 0));
  }

  flyTo(pos, lookAt) {
    this.flyTarget = pos;
    this.flyLookAt = lookAt;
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

    // Gentle flame flicker
    const s = t * 0.006;
    for (const f of this.flames) {
      const flick = 0.88 + Math.sin(s + f.phase) * 0.1 + Math.cos(s * 2.1 + f.phase) * 0.06;
      f.mesh.scale.set(1, flick, 1);
      f.light.intensity = f.baseInt * flick;
    }

    if (this.flyTarget && this.flyLookAt) {
      this.camera.position.lerp(this.flyTarget, 0.08);
      this.controls.target.lerp(this.flyLookAt, 0.08);
      if (this.camera.position.distanceTo(this.flyTarget) < 0.2) {
        this.flyTarget = null;
        this.flyLookAt = null;
      }
    }

    this.controls.update();
    this.renderer.render(this.scene, this.camera);

    // Project 3D hotspot coordinates onto viewport overlay
    if (this.showHotspots && this.hotspotEls.length) {
      const w = this.container.clientWidth;
      const h = this.container.clientHeight;
      const v = new THREE.Vector3();
      for (const item of this.hotspotEls) {
        v.copy(item.pos).project(this.camera);
        if (v.z > 1 || v.z < -1) {
          item.el.style.display = "none";
          continue;
        }
        const x = (v.x * 0.5 + 0.5) * w;
        const y = (-v.y * 0.5 + 0.5) * h;
        item.el.style.display = "inline-flex";
        item.el.style.left = `${x}px`;
        item.el.style.top = `${y}px`;
      }
    }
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
