Game.registerMod("cookie mod menu", {
	init: function () {
		const MOD = this;

		MOD.version = "3.0";
		MOD.defaults = {
			autoClick: false,
			autoClickCps: 25,
			autoGolden: false,
			skipWrath: true,
			autoStormDrops: false,
			autoReindeer: false,
			autoFortune: false,
			autoWrinkler: false,
			keepShinyWrinklers: true,
			wrinklerOnlyWhenFull: false,
			autoHarvestGarden: false,
			autoFreezeGardenMature: false,
			autoStockTrader: false,
			smartStockMode: true,
			autoFthofGood: false,
			autoBuyUpgrades: false,
			autoBuyTechUpgrades: false,
			autoBuyBuildings: false,
			autoBuyMode: "best", // "cheapest" | "best"
			bankReserveSecs: 0,
			cpsMult: 1,
			clickMult: 1,
			hotkey: "F8",
			opacity: 96,
			compactMode: false,
			minimized: false,
			posX: null,
			posY: null,
			activeTab: "automation"
		};

		MOD.state = Object.assign({}, MOD.defaults);
		MOD.isOpen = false;
		MOD.capturingKey = false;
		MOD.searchQuery = "";
		MOD.autoClickTimer = null;
		MOD.logicTickCounter = 0;
		MOD.activityLog = [];

		MOD.injectStyles();
		MOD.createToggleButton();
		MOD.createPanel();
		MOD.bindGlobalKeys();
		MOD.registerHooks();

		Game.Notify(
			"Cookie Mod Menu v" + MOD.version + " loaded!",
			`Click <b>Mod Menu</b> (top-left) or press <b>${MOD.state.hotkey}</b> to toggle.`,
			[16, 5],
			4
		);
	},

	save: function () {
		return JSON.stringify(this.state);
	},

	load: function (str) {
		if (!str) return;
		try {
			const parsed = JSON.parse(str);
			if (parsed && typeof parsed === "object") {
				this.state = Object.assign({}, this.defaults, parsed);
			}
		} catch (e) {
			console.log("Cookie Mod Menu: failed to parse save data", e);
		}
		this.syncAutoClicker();
		this.updateToggleButtonBadge();
		this.applyAppearance();
		this.applySavedPosition();
		if (this.isOpen) {
			this.renderTabs();
			this.renderTab();
		}
		Game.recalculateGains = 1;
	},

	registerHooks: function () {
		const MOD = this;

		Game.registerHook("cps", function (cps) {
			const m = parseFloat(MOD.state.cpsMult) || 1;
			return m !== 1 ? cps * m : cps;
		});

		Game.registerHook("cookiesPerClick", function (cpc) {
			const m = parseFloat(MOD.state.clickMult) || 1;
			return m !== 1 ? cpc * m : cpc;
		});

		Game.registerHook("logic", function () {
			MOD.onLogicTick();
		});
	},

	onLogicTick: function () {
		const MOD = this;
		MOD.logicTickCounter++;

		if (Game.OnAscend || Game.AscendTimer > 0) return;

		// Auto-Golden, Cookie Storm drops & Auto-Reindeer
		if (MOD.state.autoGolden || MOD.state.autoStormDrops || MOD.state.autoReindeer) {
			for (let i = Game.shimmers.length - 1; i >= 0; i--) {
				const s = Game.shimmers[i];
				if (!s) continue;
				if (s.type === "golden") {
					const isStormDrop = s.force === "cookie storm drop";
					if (isStormDrop && MOD.state.autoStormDrops) {
						s.pop();
					} else if (!isStormDrop && MOD.state.autoGolden) {
						if (MOD.state.skipWrath && s.wrath) continue;
						s.pop();
						MOD.logEvent("Popped Golden Cookie");
					}
				} else if (s.type === "reindeer" && MOD.state.autoReindeer) {
					s.pop();
					MOD.logEvent("Popped Reindeer");
				}
			}
		}

		// Auto-Fortune news ticker (every 15 ticks / 0.5s)
		if (MOD.state.autoFortune && MOD.logicTickCounter % 15 === 0) {
			if (Game.TickerEffect && Game.TickerEffect.type === "fortune" && Game.tickerL) {
				Game.tickerL.click();
				MOD.logEvent("Clicked Fortune ticker");
			}
		}

		// Auto-Wrinkler (every 30 ticks / 1s) — waits for all slots to reach mature phase when wrinklerOnlyWhenFull is ON
		if (MOD.state.autoWrinkler && MOD.logicTickCounter % 30 === 0) {
			let matureCount = 0;
			let eligibleCount = 0;
			for (let i = 0; i < Game.wrinklers.length; i++) {
				const w = Game.wrinklers[i];
				if (w.phase === 2 && w.hp > 0) {
					matureCount++;
					if (!(MOD.state.keepShinyWrinklers && w.type === 1)) eligibleCount++;
				}
			}
			const maxW = Game.getWrinklersMax();
			if (eligibleCount > 0 && (!MOD.state.wrinklerOnlyWhenFull || matureCount >= maxW)) {
				let popped = 0;
				for (let i = 0; i < Game.wrinklers.length; i++) {
					const w = Game.wrinklers[i];
					if (w.phase === 2 && w.hp > 0) {
						if (MOD.state.keepShinyWrinklers && w.type === 1) continue;
						w.hp = 0;
						popped++;
					}
				}
				if (popped > 0) MOD.logEvent(`Popped ${popped} wrinkler(s)`);
			}
		}

		// Auto-Harvest Mature Garden Plants (every 60 ticks / 2s)
		if ((MOD.state.autoHarvestGarden || MOD.state.autoFreezeGardenMature) && MOD.logicTickCounter % 60 === 0) {
			const farm = Game.Objects["Farm"];
			if (farm && farm.minigameLoaded && farm.minigame) {
				const M = farm.minigame;
				if (MOD.state.autoFreezeGardenMature && !M.freeze) {
					let maturePlants = 0;
					for (let y = 0; y < 6; y++) {
						for (let x = 0; x < 6; x++) {
							const tile = M.plot[y][x];
							if (tile[0] >= 1) {
								const plant = M.plantsById[tile[0] - 1];
								if (plant && !plant.immortal && tile[1] >= plant.mature) maturePlants++;
							}
						}
					}
					if (maturePlants > 0) {
						M.freeze = 1;
						M.toCompute = true;
						MOD.logEvent(`Auto-froze Garden (${maturePlants} mature)`);
					}
				}
				if (MOD.state.autoHarvestGarden && !MOD.state.autoFreezeGardenMature) {
					M.harvestAll(0, 1, 1);
				}
			}
		}

		// Auto-Cast FtHoF when magic is full & next cast is a high-value combo outcome (every 60 ticks / 2s)
		if (MOD.state.autoFthofGood && MOD.logicTickCounter % 60 === 0) {
			const wiz = Game.Objects["Wizard tower"];
			if (wiz && wiz.minigameLoaded && wiz.minigame) {
				const M = wiz.minigame;
				const spell = M.spells["hand of fate"];
				const cost = M.getSpellCost(spell);
				if (M.magic >= M.magicM && M.magic >= cost) {
					const pred = MOD.predictFthofAt(M.spellsCastTotal);
					if (pred && (!pred.backfire && ["Click Frenzy", "Building Special", "Free Sugar Lump"].indexOf(pred.result) >= 0 || (pred.backfire && pred.result === "Elder Frenzy"))) {
						M.castSpell(spell);
						MOD.logEvent(`Auto-cast FtHoF -> ${pred.result}`);
					}
				}
			}
		}

		// Auto-Stock Market Trader (every 90 ticks / 3s)
		if (MOD.state.autoStockTrader && MOD.logicTickCounter % 90 === 0) {
			const bank = Game.Objects["Bank"];
			if (bank && bank.minigameLoaded && bank.minigame) {
				const M = bank.minigame;
				for (let i = 0; i < M.goodsById.length; i++) {
					const g = M.goodsById[i];
					if (!g || !g.active) continue;
					const restingVal = M.getRestingVal(i);
					const maxStock = M.getGoodMaxStock(g);
					let shouldBuy = false;
					let shouldSell = false;
					if (MOD.state.smartStockMode) {
						// Modes: 0=Stable, 1=Slow Rise, 2=Slow Fall, 3=Fast Rise, 4=Fast Fall, 5=Chaotic
						const cheapThreshold = Math.max(8, restingVal * 0.45);
						const highThreshold = Math.max(40, restingVal * 1.35);
						const avoidBuy = g.mode === 4 && g.val > 6;
						if (g.val <= cheapThreshold && !avoidBuy && (g.mode === 1 || g.mode === 3 || g.mode === 0 || g.val <= 5)) {
							shouldBuy = true;
						} else if (g.stock > 0 && ((g.val >= highThreshold && (g.mode === 2 || g.mode === 4 || g.d < -0.15)) || g.val >= restingVal * 1.85)) {
							shouldSell = true;
						}
					} else {
						shouldBuy = g.val <= Math.max(8, restingVal * 0.35);
						shouldSell = g.val >= Math.max(45, restingVal * 1.45);
					}
					if (shouldBuy && g.stock < maxStock) {
						const qty = maxStock - g.stock;
						if (M.buyGood(i, qty)) MOD.logEvent(`Bought ${qty} ${g.symbol} @ $${g.val.toFixed(1)}`);
					} else if (shouldSell && g.stock > 0) {
						const qty = g.stock;
						if (M.sellGood(i, qty)) MOD.logEvent(`Sold ${qty} ${g.symbol} @ $${g.val.toFixed(1)}`);
					}
				}
			}
		}

		// Auto-Buy Upgrades (every 15 ticks / 0.5s)
		if (MOD.state.autoBuyUpgrades && MOD.logicTickCounter % 15 === 0) {
			const reserve = MOD.getBankReserve();
			for (let i = 0; i < Game.UpgradesInStore.length; i++) {
				const upg = Game.UpgradesInStore[i];
				if (!upg) continue;
				if (upg.pool === "toggle" || upg.pool === "debug") continue;
				if (!MOD.state.autoBuyTechUpgrades && upg.pool === "tech") continue;
				if (upg.isVaulted && upg.isVaulted()) continue;
				if (upg.name === "Chocolate egg") continue;
				if (upg.canBuy() && Game.cookies - upg.getPrice() >= reserve) {
					upg.buy(1);
					MOD.logEvent(`Bought upgrade: ${upg.dname || upg.name}`);
					break;
				}
			}
		}

		// Auto-Buy Buildings (every 15 ticks / 0.5s)
		if (MOD.state.autoBuyBuildings && MOD.logicTickCounter % 15 === 0) {
			MOD.autoBuyBestBuilding();
		}

		// Live HUD & dynamic tab refresh while open (every 15 ticks)
		if (MOD.isOpen && !MOD.state.minimized && MOD.logicTickCounter % 15 === 0) {
			MOD.updateLiveStats();
			if (!MOD.searchQuery) {
				if (MOD.state.activeTab === "spawners") MOD.refreshActiveBuffsList();
				else if (MOD.state.activeTab === "minigames") {
					MOD.refreshFthofBox();
					MOD.refreshMarketBox();
					MOD.refreshGardenStatus();
				} else if (MOD.state.activeTab === "automation") {
					MOD.refreshActivityLog();
				}
			}
		}
	},

	getBankReserve: function () {
		const secs = Math.max(0, parseFloat(this.state.bankReserveSecs) || 0);
		return secs > 0 ? Math.max(0, Game.cookiesPs * secs) : 0;
	},

	logEvent: function (msg) {
		const now = new Date();
		const ts = now.toTimeString().slice(0, 8);
		this.activityLog.unshift(`[${ts}] ${msg}`);
		if (this.activityLog.length > 25) this.activityLog.length = 25;
	},

	parseSmartNumber: function (raw) {
		if (raw === null || raw === undefined) return NaN;
		const cleaned = String(raw).trim().replace(/,/g, "").replace(/\s+/g, "");
		if (!cleaned) return NaN;
		const suffixMap = {
			k: 1e3, m: 1e6, b: 1e9, t: 1e12,
			qa: 1e15, qi: 1e18, sx: 1e21, sp: 1e24,
			oc: 1e27, no: 1e30, dc: 1e33, ud: 1e36, dd: 1e39
		};
		const match = cleaned.match(/^([+-]?\d*\.?\d+(?:e[+-]?\d+)?)([a-z]{1,2})?$/i);
		if (!match) return parseFloat(cleaned);
		const num = parseFloat(match[1]);
		if (isNaN(num) || !isFinite(num)) return NaN;
		const suf = (match[2] || "").toLowerCase();
		if (suf && suffixMap[suf]) return num * suffixMap[suf];
		if (suf) return NaN;
		return num;
	},

	autoBuyBestBuilding: function () {
		let candidate = null;
		let bestScore = -1;
		const reserve = this.getBankReserve();

		for (let i = 0; i < Game.ObjectsById.length; i++) {
			const obj = Game.ObjectsById[i];
			const price = obj.getPrice();
			if (price > Game.cookies || (Game.cookies - price) < reserve) continue;

			if (this.state.autoBuyMode === "cheapest") {
				if (!candidate || price < bestScore) {
					candidate = obj;
					bestScore = price;
				}
			} else {
				const rawCps = obj.amount > 0 ? obj.storedCps : (obj.baseCps || 1);
				const effCps = Math.max(0.1, rawCps * (Game.globalCpsMult || 1));
				const score = effCps / Math.max(price, 1);
				if (score > bestScore) {
					bestScore = score;
					candidate = obj;
				}
			}
		}

		if (candidate) {
			const prevBuyMode = Game.buyMode;
			Game.buyMode = 1;
			candidate.buy(1);
			Game.buyMode = prevBuyMode;
			this.logEvent(`Bought ${candidate.dname || candidate.name} (#${candidate.amount})`);
		}
	},

	syncAutoClicker: function () {
		if (this.autoClickTimer) {
			clearInterval(this.autoClickTimer);
			this.autoClickTimer = null;
		}
		if (!this.state.autoClick) return;

		const cps = Math.max(1, Math.min(50, parseInt(this.state.autoClickCps, 10) || 25));
		const intervalMs = Math.max(20, Math.floor(1000 / cps));
		this.autoClickTimer = setInterval(function () {
			if (!Game.OnAscend && Game.AscendTimer === 0 && Game.T >= 3) {
				Game.ClickCookie();
			}
		}, intervalMs);
	},

	hasActiveAutomation: function () {
		const s = this.state;
		return Boolean(
			s.autoClick ||
			s.autoGolden ||
			s.autoStormDrops ||
			s.autoReindeer ||
			s.autoFortune ||
			s.autoWrinkler ||
			s.autoHarvestGarden ||
			s.autoFreezeGardenMature ||
			s.autoStockTrader ||
			s.autoFthofGood ||
			s.autoBuyUpgrades ||
			s.autoBuyBuildings ||
			s.cpsMult !== 1 ||
			s.clickMult !== 1
		);
	},

	updateToggleButtonBadge: function () {
		const btn = l("cmmToggleBtn");
		if (!btn) return;
		if (this.hasActiveAutomation()) btn.classList.add("cmm-active");
		else btn.classList.remove("cmm-active");
	},

	predictFthofAt: function (spellsCastTotal, forceFail, overrideSeason) {
		const wiz = Game.Objects["Wizard tower"];
		if (!wiz || !wiz.minigameLoaded || !wiz.minigame) return null;
		const M = wiz.minigame;
		const spell = M.spells["hand of fate"];
		const failChance = M.getFailChance(spell);

		Math.seedrandom(Game.seed + "/" + spellsCastTotal);
		const roll = Math.random();
		const willBackfire = typeof forceFail === "boolean" ? forceFail : !(roll < 1 - failChance);

		// Match Game.shimmer('golden', ...) initFunc RNG consumption
		const activeSeason = typeof overrideSeason === "string" ? overrideSeason : Game.season;
		if (activeSeason === "valentines" || activeSeason === "easter") {
			Math.random();
		}
		Math.random(); // x
		Math.random(); // y

		let result = "";
		if (!willBackfire) {
			const choices = [];
			choices.push("Frenzy", "Lucky");
			if (!Game.hasBuff("Dragonflight")) choices.push("Click Frenzy");
			if (Math.random() < 0.1) choices.push("Cookie Storm", "Cookie Storm", "Blab");
			if (Game.BuildingsOwned >= 10 && Math.random() < 0.25) choices.push("Building Special");
			let forcedDrop = false;
			if (Math.random() < 0.15) forcedDrop = true;
			const finalChoices = forcedDrop ? ["Cookie Storm Drop"] : choices;
			if (Math.random() < 0.0001) finalChoices.push("Free Sugar Lump");
			result = finalChoices[Math.floor(Math.random() * finalChoices.length)];
		} else {
			const choices = ["Clot", "Ruin"];
			if (Math.random() < 0.1) choices.push("Cursed Finger", "Elder Frenzy");
			if (Math.random() < 0.003) choices.push("Free Sugar Lump");
			let blabOverride = false;
			if (Math.random() < 0.1) blabOverride = true;
			const finalChoices = blabOverride ? ["Blab"] : choices;
			result = finalChoices[Math.floor(Math.random() * finalChoices.length)];
		}
		Math.seedrandom();
		return { result: result, backfire: willBackfire, failChance: failChance };
	},

	injectStyles: function () {
		if (l("cmmStyles")) return;
		const style = document.createElement("style");
		style.id = "cmmStyles";
		style.textContent = `
			#cmmToggleBtn {
				position: absolute;
				top: 8px;
				left: 8px;
				z-index: 1000000002;
				display: inline-flex;
				align-items: center;
				gap: 6px;
				padding: 5px 10px;
				cursor: pointer;
				user-select: none;
				font-size: 12px;
				line-height: 16px;
			}
			#cmmToggleBtn .cmm-dot {
				width: 7px;
				height: 7px;
				border-radius: 50%;
				background: rgba(255,255,255,0.2);
				box-shadow: inset 0 1px 2px rgba(0,0,0,0.8);
			}
			#cmmToggleBtn.cmm-active .cmm-dot {
				background: #5f5;
				box-shadow: 0 0 6px #5f5;
			}
			#cmmPanel {
				display: none;
				position: fixed;
				top: 52px;
				left: 52px;
				width: 660px;
				max-width: calc(100vw - 24px);
				max-height: calc(100vh - 24px);
				z-index: 1000000005;
				flex-direction: column;
				overflow: hidden;
				background: #161822;
				color: #e2e8f0;
				border: 1px solid #2d3348;
				border-radius: 8px;
				box-shadow: 0 18px 46px rgba(0,0,0,0.85), 0 0 0 1px rgba(125,207,255,0.12) inset;
				font-family: "Inter", "Segoe UI", "DejaVu Sans", sans-serif;
			}
			#cmmPanel.cmm-open {
				display: flex;
			}
			#cmmPanel.cmm-minimized #cmmStatsBar,
			#cmmPanel.cmm-minimized #cmmTabs,
			#cmmPanel.cmm-minimized #cmmSearchBar,
			#cmmPanel.cmm-minimized #cmmBody {
				display: none !important;
			}
			#cmmPanel.cmm-compact .cmm-row {
				padding: 3px 0;
			}
			#cmmPanel.cmm-compact .cmm-row-desc {
				display: none;
			}
			#cmmHeader {
				display: flex;
				align-items: center;
				justify-content: space-between;
				padding: 9px 12px;
				background: #12141c;
				border-bottom: 1px solid #2d3348;
				cursor: move;
				user-select: none;
			}
			#cmmHeaderTitle {
				display: flex;
				align-items: center;
				gap: 8px;
				font-size: 16px;
				color: #f8fafc;
				text-shadow: 0 1px 3px #000;
			}
			#cmmHeaderSub {
				font-size: 11px;
				color: #7dcfff;
				font-weight: bold;
				background: #172a45;
				padding: 1px 6px;
				border-radius: 8px;
			}
			#cmmHeaderActions {
				display: flex;
				align-items: center;
				gap: 5px;
			}
			.cmm-hdr-btn {
				font-size: 13px !important;
				line-height: 14px !important;
				padding: 2px 7px !important;
				cursor: pointer;
			}
			#cmmStatsBar {
				display: flex;
				flex-wrap: wrap;
				gap: 6px 12px;
				padding: 7px 12px;
				font-size: 11px;
				color: #94a3b8;
				background: #1e2230;
				border-bottom: 1px solid #2d3348;
			}
			#cmmStatsBar b {
				color: #f8fafc;
			}
			#cmmStatsBar .cmm-gc-ready {
				color: #fbbf24;
			}
			#cmmStatsBar .cmm-combo-hot {
				color: #4ade80;
				background: #14332a;
				padding: 0 5px;
				border-radius: 4px;
			}
			#cmmTabs {
				display: flex;
				flex-wrap: wrap;
				gap: 4px;
				padding: 7px 12px 5px 12px;
				background: #12141c;
				border-bottom: 1px solid #2d3348;
			}
			.cmm-tab {
				padding: 4px 10px;
				font-size: 11.5px;
				cursor: pointer;
				border: 1px solid #2d3348;
				background: #161822;
				color: #94a3b8;
				border-radius: 5px;
				user-select: none;
			}
			.cmm-tab:hover {
				color: #f8fafc;
				border-color: #7aa2f7;
			}
			.cmm-tab.cmm-tab-active {
				color: #7dcfff;
				border-color: #7dcfff;
				background: #172a45;
				font-weight: bold;
			}
			#cmmSearchBar {
				display: flex;
				align-items: center;
				gap: 6px;
				padding: 5px 12px;
				background: #141722;
				border-bottom: 1px solid #2d3348;
			}
			#cmmSearchInput {
				flex: 1;
				background: #12141c;
				color: #e2e8f0;
				border: 1px solid #333b54;
				border-radius: 5px;
				padding: 4px 8px;
				font-size: 11.5px;
			}
			#cmmSearchInput:focus {
				outline: none;
				border-color: #7dcfff;
			}
			#cmmBody {
				padding: 10px 14px 14px 14px;
				overflow-y: auto;
				max-height: 510px;
				font-size: 12px;
				line-height: 1.45;
			}
			.cmm-section-title {
				font-size: 12.5px;
				font-weight: bold;
				color: #7aa2f7;
				text-transform: uppercase;
				letter-spacing: 0.04em;
				margin: 12px 0 6px 0;
				padding-bottom: 3px;
				border-bottom: 1px solid #2d3348;
			}
			.cmm-section-title:first-child {
				margin-top: 0;
			}
			.cmm-row {
				display: flex;
				align-items: center;
				justify-content: space-between;
				gap: 10px;
				padding: 5px 0;
				border-bottom: 1px dashed #2d3348;
			}
			.cmm-row-info {
				flex: 1;
				min-width: 0;
			}
			.cmm-row-label {
				color: #e2e8f0;
				font-weight: 600;
			}
			.cmm-row-desc {
				color: #94a3b8;
				font-size: 11px;
			}
			.cmm-btn-grid {
				display: flex;
				flex-wrap: wrap;
				gap: 5px;
				margin: 6px 0;
			}
			.cmm-input-row {
				display: flex;
				align-items: center;
				flex-wrap: wrap;
				gap: 6px;
				margin: 6px 0;
			}
			.cmm-input {
				background: #141722;
				color: #e2e8f0;
				border: 1px solid #333b54;
				border-radius: 5px;
				padding: 4px 8px;
				font-size: 12px;
				width: 170px;
			}
			.cmm-select {
				background: #141722;
				color: #e2e8f0;
				border: 1px solid #333b54;
				border-radius: 5px;
				padding: 4px 6px;
				font-size: 12px;
				max-width: 220px;
			}
			.cmm-slider-wrap {
				display: flex;
				align-items: center;
				gap: 8px;
				min-width: 170px;
			}
			.cmm-slider-wrap input[type="range"] {
				width: 115px;
				accent-color: #7dcfff;
			}
			.cmm-pill {
				display: inline-block;
				min-width: 44px;
				text-align: right;
				color: #7dcfff;
				font-weight: bold;
			}
			.cmm-box {
				background: #1e2230;
				border: 1px solid #2d3348;
				border-radius: 6px;
				padding: 8px 10px;
				margin: 6px 0;
			}
			.cmm-market-table {
				width: 100%;
				border-collapse: collapse;
				font-size: 11px;
			}
			.cmm-market-table th {
				text-align: left;
				color: #94a3b8;
				border-bottom: 1px solid #2d3348;
				padding: 3px 4px;
			}
			.cmm-market-table td {
				padding: 3px 4px;
				border-bottom: 1px dashed #2d3348;
			}
			.cmm-mode-up { color: #4ade80; }
			.cmm-mode-down { color: #fb7185; }
			.cmm-mode-flat { color: #94a3b8; }
			.cmm-mode-chaos { color: #fbbf24; }
			.cmm-log-box {
				max-height: 110px;
				overflow-y: auto;
				font-family: monospace;
				font-size: 10.5px;
				color: #94a3b8;
			}
			.cmm-buff-item {
				display: flex;
				align-items: center;
				justify-content: space-between;
				gap: 8px;
				padding: 3px 0;
				border-bottom: 1px dashed #2d3348;
				font-size: 11.5px;
			}
			.cmm-buff-item:last-child {
				border-bottom: none;
			}
			#cmmPanel a.option {
				margin: 0;
				cursor: pointer;
				user-select: none;
				background: #1e2230;
				color: #e2e8f0;
				border: 1px solid #333b54;
				border-radius: 5px;
				padding: 3px 8px;
				text-decoration: none;
			}
			#cmmPanel a.option:hover {
				border-color: #7dcfff;
				color: #f8fafc;
			}
			#cmmPanel a.option.neato {
				background: #172a45;
				border-color: #7aa2f7;
				color: #7dcfff;
			}
			#cmmPanel a.option.warning {
				background: #3a1922;
				border-color: #881337;
				color: #fb7185;
			}
			#cmmPanel a.option.cmm-on {
				border-color: #4ade80;
				color: #4ade80;
				background: #14332a;
			}
		`;
		document.head.appendChild(style);
	},

	createToggleButton: function () {
		if (l("cmmToggleBtn")) return;
		const MOD = this;
		const btn = document.createElement("a");
		btn.id = "cmmToggleBtn";
		btn.className = "option smallFancyButton";
		btn.innerHTML = `<span class="cmm-dot"></span><span>Mod Menu</span>`;
		btn.title = `Toggle Cookie Mod Menu (${MOD.state.hotkey})`;
		AddEvent(btn, "click", function () {
			PlaySound("snd/tick.mp3");
			MOD.togglePanel();
		});
		const parent = l("game") || document.body;
		parent.appendChild(btn);
		this.updateToggleButtonBadge();
	},

	createPanel: function () {
		if (l("cmmPanel")) return;
		const MOD = this;

		const panel = document.createElement("div");
		panel.id = "cmmPanel";
		panel.className = "framed";
		panel.innerHTML = `
			<div id="cmmHeader">
				<div id="cmmHeaderTitle" class="titleFont">
					<span>Cookie Mod Menu</span>
					<span id="cmmHeaderSub">v${MOD.version}</span>
				</div>
				<div id="cmmHeaderActions">
					<a id="cmmMinBtn" class="option cmm-hdr-btn" title="Minimize / Expand">_</a>
					<a id="cmmCloseBtn" class="option warning cmm-hdr-btn" title="Close (Esc)">x</a>
				</div>
			</div>
			<div id="cmmStatsBar"></div>
			<div id="cmmTabs"></div>
			<div id="cmmSearchBar">
				<input id="cmmSearchInput" type="text" placeholder="Search all options, buffs, tools...">
				<a id="cmmSearchClear" class="option" style="padding:3px 7px;font-size:11px;">Clear</a>
			</div>
			<div id="cmmBody"></div>
		`;

		(l("game") || document.body).appendChild(panel);

		AddEvent(l("cmmMinBtn"), "click", function (e) {
			e.stopPropagation();
			PlaySound("snd/tick.mp3");
			MOD.state.minimized = !MOD.state.minimized;
			MOD.applyAppearance();
		});

		AddEvent(l("cmmCloseBtn"), "click", function (e) {
			e.stopPropagation();
			PlaySound("snd/tickOff.mp3");
			MOD.togglePanel(false);
		});

		AddEvent(l("cmmSearchInput"), "input", function (e) {
			MOD.searchQuery = e.target.value || "";
			MOD.renderTab();
		});

		AddEvent(l("cmmSearchClear"), "click", function () {
			PlaySound("snd/tick.mp3");
			MOD.searchQuery = "";
			const inp = l("cmmSearchInput");
			if (inp) inp.value = "";
			MOD.renderTab();
		});

		this.makeDraggable(panel, l("cmmHeader"));
		this.applyAppearance();
		this.applySavedPosition();
		this.renderTabs();
		this.renderTab();
	},

	applyAppearance: function () {
		const panel = l("cmmPanel");
		if (!panel) return;
		const op = Math.max(55, Math.min(100, parseInt(this.state.opacity, 10) || 95));
		panel.style.opacity = (op / 100).toFixed(2);
		panel.classList.toggle("cmm-compact", Boolean(this.state.compactMode));
		panel.classList.toggle("cmm-minimized", Boolean(this.state.minimized));
		const minBtn = l("cmmMinBtn");
		if (minBtn) minBtn.textContent = this.state.minimized ? "+" : "_";
	},

	applySavedPosition: function () {
		const panel = l("cmmPanel");
		if (!panel) return;
		if (typeof this.state.posX === "number" && typeof this.state.posY === "number") {
			const maxX = Math.max(10, window.innerWidth - 200);
			const maxY = Math.max(10, window.innerHeight - 100);
			panel.style.left = Math.min(Math.max(8, this.state.posX), maxX) + "px";
			panel.style.top = Math.min(Math.max(8, this.state.posY), maxY) + "px";
		}
	},

	makeDraggable: function (panel, handle) {
		const MOD = this;
		let dragging = false;
		let offsetX = 0;
		let offsetY = 0;

		AddEvent(handle, "mousedown", function (e) {
			if (e.target && (e.target.id === "cmmCloseBtn" || e.target.id === "cmmMinBtn")) return;
			dragging = true;
			const rect = panel.getBoundingClientRect();
			offsetX = e.clientX - rect.left;
			offsetY = e.clientY - rect.top;
			e.preventDefault();
		});

		AddEvent(window, "mousemove", function (e) {
			if (!dragging) return;
			const x = Math.min(Math.max(0, e.clientX - offsetX), Math.max(0, window.innerWidth - panel.offsetWidth));
			const y = Math.min(Math.max(0, e.clientY - offsetY), Math.max(0, window.innerHeight - panel.offsetHeight));
			panel.style.left = x + "px";
			panel.style.top = y + "px";
			MOD.state.posX = x;
			MOD.state.posY = y;
		});

		AddEvent(window, "mouseup", function () {
			dragging = false;
		});

		AddEvent(window, "resize", function () {
			if (!panel) return;
			const rect = panel.getBoundingClientRect();
			const maxX = Math.max(8, window.innerWidth - panel.offsetWidth);
			const maxY = Math.max(8, window.innerHeight - 60);
			if (rect.left > maxX) panel.style.left = maxX + "px";
			if (rect.top > maxY) panel.style.top = maxY + "px";
		});
	},

	bindGlobalKeys: function () {
		const MOD = this;
		AddEvent(window, "keydown", function (e) {
			if (MOD.capturingKey) {
				e.preventDefault();
				e.stopPropagation();
				MOD.capturingKey = false;
				if (e.key && e.key !== "Escape") {
					MOD.state.hotkey = e.key;
					const tbtn = l("cmmToggleBtn");
					if (tbtn) tbtn.title = `Toggle Cookie Mod Menu (${MOD.state.hotkey})`;
					MOD.logEvent(`Rebound hotkey to ${e.key}`);
				}
				if (MOD.isOpen) MOD.renderTab();
				return;
			}
			const tag = document.activeElement ? document.activeElement.tagName : "";
			if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
				if (e.key === "Escape" && MOD.isOpen) {
					if (MOD.searchQuery) {
						MOD.searchQuery = "";
						const inp = l("cmmSearchInput");
						if (inp) inp.value = "";
						MOD.renderTab();
					} else {
						MOD.togglePanel(false);
					}
				}
				return;
			}

			if (e.key && e.key.toLowerCase() === MOD.state.hotkey.toLowerCase()) {
				if (MOD.state.hotkey.length === 1 && Game.promptOn) return;
				e.preventDefault();
				PlaySound("snd/tick.mp3");
				MOD.togglePanel();
			} else if (e.key === "Escape" && MOD.isOpen) {
				if (MOD.searchQuery) {
					MOD.searchQuery = "";
					const inp = l("cmmSearchInput");
					if (inp) inp.value = "";
					MOD.renderTab();
				} else {
					PlaySound("snd/tickOff.mp3");
					MOD.togglePanel(false);
				}
			}
		});
	},

	togglePanel: function (forceState) {
		const panel = l("cmmPanel");
		if (!panel) return;
		this.isOpen = typeof forceState === "boolean" ? forceState : !this.isOpen;
		if (this.isOpen) {
			panel.classList.add("cmm-open");
			this.updateLiveStats();
			this.renderTab();
		} else {
			panel.classList.remove("cmm-open");
		}
	},

	tabs: [
		{ id: "automation", label: "Automation" },
		{ id: "economy", label: "Economy" },
		{ id: "spawners", label: "Spawners & Buffs" },
		{ id: "minigames", label: "Minigames & FtHoF" },
		{ id: "world", label: "World & Buildings" },
		{ id: "dev", label: "Unlocks & Settings" }
	],

	renderTabs: function () {
		const MOD = this;
		const wrap = l("cmmTabs");
		if (!wrap) return;
		wrap.innerHTML = "";
		this.tabs.forEach(function (tab) {
			const el = document.createElement("div");
			el.className = "cmm-tab" + (MOD.state.activeTab === tab.id ? " cmm-tab-active" : "");
			el.textContent = tab.label;
			AddEvent(el, "click", function () {
				PlaySound("snd/tick.mp3");
				MOD.state.activeTab = tab.id;
				MOD.searchQuery = "";
				const inp = l("cmmSearchInput");
				if (inp) inp.value = "";
				MOD.renderTabs();
				MOD.renderTab();
			});
			wrap.appendChild(el);
		});
	},

	updateLiveStats: function () {
		const bar = l("cmmStatsBar");
		if (!bar) return;
		const lumps = typeof Game.lumps === "number" ? Beautify(Game.lumps) : "0";
		const hc = typeof Game.heavenlyChips === "number" ? Beautify(Game.heavenlyChips) : "0";
		const gc = Game.shimmerTypes && Game.shimmerTypes["golden"];
		let gcStr = "N/A";
		if (gc) {
			if (gc.n > 0) {
				gcStr = '<b class="cmm-gc-ready">ON SCREEN</b>';
			} else {
				const minS = Math.max(0, Math.ceil((gc.minTime - gc.time) / Game.fps));
				const maxS = Math.max(0, Math.ceil((gc.maxTime - gc.time) / Game.fps));
				gcStr = minS > 0 ? `<b>${minS}–${maxS}s</b>` : `<b class="cmm-gc-ready">Ready (~${maxS}s)</b>`;
			}
		}
		const buffsCount = Object.keys(Game.buffs || {}).length;
		const wiz = Game.Objects["Wizard tower"];
		let magicStr = "Locked";
		if (wiz && wiz.minigameLoaded && wiz.minigame) {
			magicStr = `<b>${Math.floor(wiz.minigame.magic)}/${wiz.minigame.magicM}</b>`;
		}
		let activeW = 0;
		let storedW = 0;
		for (let i = 0; i < Game.wrinklers.length; i++) {
			const w = Game.wrinklers[i];
			if (w.phase > 0) {
				activeW++;
				storedW += w.sucked * (w.type === 1 ? 3.3 : 1.1);
			}
		}
		const maxW = Game.getWrinklersMax();
		const hasCombo = Game.hasBuff("Frenzy") && (Game.hasBuff("Click frenzy") || Game.hasBuff("Dragonflight") || Game.hasBuff("Elder frenzy"));
		bar.innerHTML = `
			<span>Cookies: <b>${Beautify(Game.cookies)}</b></span>
			<span>CpS: <b>${Beautify(Game.cookiesPs * (1 - Game.cpsSucked), 1)}</b></span>
			<span>Lumps: <b>${lumps}</b></span>
			<span>HC: <b>${hc}</b></span>
			<span>Next GC: ${gcStr}</span>
			<span>Magic: ${magicStr}</span>
			<span>Wrinklers: <b>${activeW}/${maxW}</b>${storedW > 0 ? ` (${Beautify(storedW)})` : ""}</span>
			<span>Buffs: <b>${buffsCount}</b></span>
			${hasCombo ? '<span class="cmm-combo-hot"><b>COMBO ACTIVE</b></span>' : ""}
		`;
	},

	renderTab: function () {
		const body = l("cmmBody");
		if (!body) return;
		body.innerHTML = "";
		this.updateLiveStats();

		const query = (this.searchQuery || "").trim().toLowerCase();
		if (query) {
			this.renderSearchAll(body, query);
			return;
		}

		this.renderTabById(body, this.state.activeTab);
	},

	renderTabById: function (body, tabId) {
		switch (tabId) {
			case "automation":
				this.renderAutomationTab(body);
				break;
			case "economy":
				this.renderEconomyTab(body);
				break;
			case "spawners":
				this.renderSpawnersTab(body);
				break;
			case "minigames":
				this.renderMinigamesTab(body);
				break;
			case "world":
				this.renderWorldTab(body);
				break;
			case "dev":
				this.renderDevTab(body);
				break;
			default:
				this.renderAutomationTab(body);
		}
	},

	renderSearchAll: function (body, query) {
		const MOD = this;
		let totalMatches = 0;

		this.tabs.forEach(function (tab) {
			const group = document.createElement("div");
			MOD.renderTabById(group, tab.id);

			const children = Array.from(group.children);
			let currentSection = null;
			let sectionMatches = 0;
			const toShow = [];

			const flushSection = function () {
				if (currentSection && sectionMatches === 0) {
					currentSection.style.display = "none";
				}
			};

			children.forEach(function (el) {
				if (el.classList.contains("cmm-section-title")) {
					flushSection();
					currentSection = el;
					sectionMatches = 0;
					return;
				}
				const text = (el.textContent || "").toLowerCase();
				if (text.includes(query)) {
					sectionMatches++;
					totalMatches++;
				} else {
					el.style.display = "none";
				}
				toShow.push(el);
			});
			flushSection();

			if (toShow.some(function (el) { return el.style.display !== "none"; })) {
				const header = document.createElement("div");
				header.className = "cmm-row-desc";
				header.style.margin = "8px 0 4px 0";
				header.style.color = "#8fd";
				header.textContent = "Tab: " + tab.label;
				body.appendChild(header);
				body.appendChild(group);
			}
		});

		if (totalMatches === 0) {
			const empty = document.createElement("div");
			empty.className = "cmm-box";
			empty.textContent = `No mod menu controls matched "${this.searchQuery}".`;
			body.appendChild(empty);
		}
	},

	addSectionTitle: function (parent, text) {
		const div = document.createElement("div");
		div.className = "cmm-section-title";
		div.textContent = text;
		parent.appendChild(div);
	},

	addToggleRow: function (parent, label, desc, stateKey, onChange) {
		const MOD = this;
		const row = document.createElement("div");
		row.className = "cmm-row";

		const info = document.createElement("div");
		info.className = "cmm-row-info";
		info.innerHTML = `<div class="cmm-row-label">${label}</div><div class="cmm-row-desc">${desc}</div>`;

		const btn = document.createElement("a");
		const refreshBtn = function () {
			const on = Boolean(MOD.state[stateKey]);
			btn.className = "option " + (on ? "cmm-on" : "off");
			btn.textContent = on ? "ON" : "OFF";
		};
		refreshBtn();

		AddEvent(btn, "click", function () {
			PlaySound("snd/tick.mp3");
			MOD.state[stateKey] = !MOD.state[stateKey];
			refreshBtn();
			MOD.updateToggleButtonBadge();
			if (onChange) onChange(MOD.state[stateKey]);
		});

		row.appendChild(info);
		row.appendChild(btn);
		parent.appendChild(row);
	},

	addActionButton: function (parent, label, onClick, extraClass) {
		const btn = document.createElement("a");
		btn.className = "option " + (extraClass || "");
		btn.textContent = label;
		AddEvent(btn, "click", function () {
			PlaySound("snd/tick.mp3");
			onClick();
		});
		parent.appendChild(btn);
		return btn;
	},

	renderAutomationTab: function (body) {
		const MOD = this;

		this.addSectionTitle(body, "Clicking & Shimmers");
		this.addToggleRow(
			body,
			"Auto-Clicker",
			"Automatically clicks the big cookie at your chosen rate.",
			"autoClick",
			function () { MOD.syncAutoClicker(); }
		);

		const cpsRow = document.createElement("div");
		cpsRow.className = "cmm-row";
		cpsRow.innerHTML = `
			<div class="cmm-row-info">
				<div class="cmm-row-label">Auto-Clicker Speed</div>
				<div class="cmm-row-desc">Cookie Clicker caps clicks at 50/sec.</div>
			</div>
			<div class="cmm-slider-wrap">
				<input type="range" min="1" max="50" value="${MOD.state.autoClickCps}">
				<span class="cmm-pill">${MOD.state.autoClickCps} /s</span>
			</div>
		`;
		body.appendChild(cpsRow);
		const cpsSlider = cpsRow.querySelector("input");
		const cpsValEl = cpsRow.querySelector(".cmm-pill");
		AddEvent(cpsSlider, "input", function (e) {
			const val = parseInt(e.target.value, 10) || 25;
			MOD.state.autoClickCps = val;
			cpsValEl.textContent = val + " /s";
			MOD.syncAutoClicker();
		});

		this.addToggleRow(body, "Auto-Golden Cookie", "Automatically clicks Golden Cookies on screen.", "autoGolden");
		this.addToggleRow(body, "Skip Wrath Cookies", "Avoid auto-clicking red Wrath Cookies.", "skipWrath");
		this.addToggleRow(body, "Auto-Pop Cookie Storm Drops", "Automatically clicks Cookie Storm drops as they appear.", "autoStormDrops");
		this.addToggleRow(body, "Auto-Reindeer", "Automatically clicks holiday Reindeer.", "autoReindeer");
		this.addToggleRow(body, "Auto-Fortune Ticker", "Automatically clicks Fortune news ticker messages.", "autoFortune");

		this.addSectionTitle(body, "Wrinklers & Minigame Automation");
		this.addToggleRow(body, "Auto-Pop Wrinklers", "Automatically pops mature wrinklers.", "autoWrinkler");
		this.addToggleRow(body, "Preserve Shiny Wrinklers", "Do not auto-pop rare shiny wrinklers.", "keepShinyWrinklers");
		this.addToggleRow(body, "Pop Only When Ring Is Full", "Wait until all wrinkler slots are filled before popping.", "wrinklerOnlyWhenFull");
		this.addToggleRow(body, "Auto-Harvest Mature Garden", "Automatically harvests mature non-immortal Garden plants.", "autoHarvestGarden");
		this.addToggleRow(body, "Auto-Freeze Garden on Mature", "Automatically freezes the Garden once any non-immortal plant matures (pauses auto-harvest).", "autoFreezeGardenMature");
		this.addToggleRow(body, "Auto-Cast FtHoF (Good Outcomes)", "When magic is full, auto-casts Force the Hand of Fate if Click Frenzy, Elder Frenzy, Building Special, or Lump is next.", "autoFthofGood");
		this.addToggleRow(body, "Auto-Trade Stock Market", "Automatically buys low and sells high on the Stock Market.", "autoStockTrader");
		this.addToggleRow(body, "Smart Mode-Aware Trading", "Reads live stock trend modes (Stable/Rise/Fall/Chaotic) to avoid Fast Fall crashes and maximize peaks.", "smartStockMode");

		this.addSectionTitle(body, "Purchasing & Bank Reserve");
		this.addToggleRow(body, "Auto-Buy Upgrades", "Buys affordable non-toggle, non-vaulted upgrades.", "autoBuyUpgrades");
		this.addToggleRow(body, "Include Research/Tech Upgrades", "Allow Auto-Buy to purchase Bingo Center / Grandmapocalypse tech.", "autoBuyTechUpgrades");
		this.addToggleRow(body, "Auto-Buy Buildings", "Automatically buys buildings when affordable.", "autoBuyBuildings");

		const modeRow = document.createElement("div");
		modeRow.className = "cmm-row";
		modeRow.innerHTML = `
			<div class="cmm-row-info">
				<div class="cmm-row-label">Building Priority</div>
				<div class="cmm-row-desc">Choose between best CpS per cookie (adjusted by global mult) or cheapest building.</div>
			</div>
			<select class="cmm-select">
				<option value="best" ${MOD.state.autoBuyMode === "best" ? "selected" : ""}>Best CpS / Cost</option>
				<option value="cheapest" ${MOD.state.autoBuyMode === "cheapest" ? "selected" : ""}>Cheapest</option>
			</select>
		`;
		body.appendChild(modeRow);
		AddEvent(modeRow.querySelector("select"), "change", function (e) {
			MOD.state.autoBuyMode = e.target.value;
		});

		const resRow = document.createElement("div");
		resRow.className = "cmm-row";
		resRow.innerHTML = `
			<div class="cmm-row-info">
				<div class="cmm-row-label">Bank Reserve (Auto-Buy Protection)</div>
				<div class="cmm-row-desc">Never let Auto-Buy drop cookies below this many seconds of CpS (6000s protects max Lucky!).</div>
			</div>
			<select class="cmm-select">
				${[
					[0, "None (0s)"],
					[120, "2 min CpS (120s)"],
					[900, "15 min CpS (900s)"],
					[6000, "Lucky Bank (6000s)"],
					[42000, "Frenzy+Lucky (42000s)"]
				].map(function (opt) {
					return `<option value="${opt[0]}" ${Number(MOD.state.bankReserveSecs) === opt[0] ? "selected" : ""}>${opt[1]}</option>`;
				}).join("")}
			</select>
		`;
		body.appendChild(resRow);
		AddEvent(resRow.querySelector("select"), "change", function (e) {
			MOD.state.bankReserveSecs = parseInt(e.target.value, 10) || 0;
		});

		this.addSectionTitle(body, "Recent Activity Log");
		const logBox = document.createElement("div");
		logBox.id = "cmmActivityLogBox";
		logBox.className = "cmm-box cmm-log-box";
		body.appendChild(logBox);
		this.refreshActivityLog(logBox);
	},

	refreshActivityLog: function (boxEl) {
		const box = boxEl || l("cmmActivityLogBox");
		if (!box) return;
		if (this.activityLog.length === 0) {
			box.textContent = "No automated actions logged yet.";
			return;
		}
		box.innerHTML = this.activityLog.map(function (line) {
			return `<div>${line}</div>`;
		}).join("");
	},

	renderEconomyTab: function (body) {
		const MOD = this;

		this.addSectionTitle(body, "Cookies");
		const cookieGrid = document.createElement("div");
		cookieGrid.className = "cmm-btn-grid";
		[
			{ label: "+1K", val: 1e3 },
			{ label: "+1M", val: 1e6 },
			{ label: "+1B", val: 1e9 },
			{ label: "+1T", val: 1e12 },
			{ label: "+1Qa", val: 1e15 },
			{ label: "+1Qi", val: 1e18 },
			{ label: "+1Sx", val: 1e21 },
			{ label: "+1Oc", val: 1e27 }
		].forEach(function (p) {
			MOD.addActionButton(cookieGrid, p.label, function () {
				Game.Earn(p.val);
				MOD.updateLiveStats();
			});
		});
		MOD.addActionButton(cookieGrid, "x10 Cookies", function () {
			Game.Earn(Math.max(10, Game.cookies * 9));
			MOD.updateLiveStats();
		}, "neato");
		MOD.addActionButton(cookieGrid, "/10 Cookies", function () {
			Game.cookies = Math.floor(Game.cookies / 10);
			MOD.updateLiveStats();
		});
		body.appendChild(cookieGrid);

		const customRow = document.createElement("div");
		customRow.className = "cmm-input-row";
		const customInput = document.createElement("input");
		customInput.className = "cmm-input";
		customInput.type = "text";
		customInput.placeholder = "e.g. 1.5Qa, 500M, 1e18";
		customRow.appendChild(customInput);
		MOD.addActionButton(customRow, "Add Amount", function () {
			const val = MOD.parseSmartNumber(customInput.value);
			if (!isNaN(val) && isFinite(val) && val > 0) {
				Game.Earn(val);
				MOD.logEvent(`Added ${Beautify(val)} cookies`);
				MOD.updateLiveStats();
			}
		}, "neato");
		MOD.addActionButton(customRow, "Set Cookies", function () {
			const val = MOD.parseSmartNumber(customInput.value);
			if (!isNaN(val) && isFinite(val) && val >= 0) {
				Game.cookies = val;
				Game.cookiesEarned = Math.max(Game.cookiesEarned, val);
				MOD.logEvent(`Set cookies to ${Beautify(val)}`);
				MOD.updateLiveStats();
			}
		});
		body.appendChild(customRow);

		this.addSectionTitle(body, "Multipliers (CpS & Click)");
		const multPresets = [1, 2, 5, 10, 50, 100, 1000];

		const cpsMultRow = document.createElement("div");
		cpsMultRow.className = "cmm-row";
		cpsMultRow.innerHTML = `<div class="cmm-row-info"><div class="cmm-row-label">CpS Multiplier (Current: <b>${MOD.state.cpsMult}x</b>)</div><div class="cmm-row-desc">Multiplies total Cookies per Second via mod hook.</div></div>`;
		const cpsBtns = document.createElement("div");
		cpsBtns.className = "cmm-btn-grid";
		multPresets.forEach(function (m) {
			MOD.addActionButton(cpsBtns, m + "x", function () {
				MOD.state.cpsMult = m;
				Game.recalculateGains = 1;
				MOD.updateToggleButtonBadge();
				MOD.renderTab();
			}, MOD.state.cpsMult === m ? "cmm-on" : "");
		});
		cpsMultRow.appendChild(cpsBtns);
		body.appendChild(cpsMultRow);

		const cpsCustomRow = document.createElement("div");
		cpsCustomRow.className = "cmm-input-row";
		const cpsCustomInp = document.createElement("input");
		cpsCustomInp.className = "cmm-input";
		cpsCustomInp.type = "number";
		cpsCustomInp.min = "0.1";
		cpsCustomInp.step = "any";
		cpsCustomInp.placeholder = "Custom CpS mult";
		cpsCustomRow.appendChild(cpsCustomInp);
		MOD.addActionButton(cpsCustomRow, "Set CpS Mult", function () {
			const v = parseFloat(cpsCustomInp.value);
			if (!isNaN(v) && isFinite(v) && v > 0) {
				MOD.state.cpsMult = v;
				Game.recalculateGains = 1;
				MOD.updateToggleButtonBadge();
				MOD.renderTab();
			}
		});
		body.appendChild(cpsCustomRow);

		const clickMultRow = document.createElement("div");
		clickMultRow.className = "cmm-row";
		clickMultRow.innerHTML = `<div class="cmm-row-info"><div class="cmm-row-label">Click Multiplier (Current: <b>${MOD.state.clickMult}x</b>)</div><div class="cmm-row-desc">Multiplies Cookies per Click via mod hook.</div></div>`;
		const clickBtns = document.createElement("div");
		clickBtns.className = "cmm-btn-grid";
		multPresets.forEach(function (m) {
			MOD.addActionButton(clickBtns, m + "x", function () {
				MOD.state.clickMult = m;
				Game.recalculateGains = 1;
				MOD.updateToggleButtonBadge();
				MOD.renderTab();
			}, MOD.state.clickMult === m ? "cmm-on" : "");
		});
		clickMultRow.appendChild(clickBtns);
		body.appendChild(clickMultRow);

		const clickCustomRow = document.createElement("div");
		clickCustomRow.className = "cmm-input-row";
		const clickCustomInp = document.createElement("input");
		clickCustomInp.className = "cmm-input";
		clickCustomInp.type = "number";
		clickCustomInp.min = "0.1";
		clickCustomInp.step = "any";
		clickCustomInp.placeholder = "Custom Click mult";
		clickCustomRow.appendChild(clickCustomInp);
		MOD.addActionButton(clickCustomRow, "Set Click Mult", function () {
			const v = parseFloat(clickCustomInp.value);
			if (!isNaN(v) && isFinite(v) && v > 0) {
				MOD.state.clickMult = v;
				Game.recalculateGains = 1;
				MOD.updateToggleButtonBadge();
				MOD.renderTab();
			}
		});
		body.appendChild(clickCustomRow);

		this.addSectionTitle(body, "Sugar Lumps & Heavenly Chips");
		const lumpGrid = document.createElement("div");
		lumpGrid.className = "cmm-btn-grid";
		MOD.addActionButton(lumpGrid, "+1 Lump", function () { Game.gainLumps(1); MOD.updateLiveStats(); }, "neato");
		MOD.addActionButton(lumpGrid, "+10 Lumps", function () { Game.gainLumps(10); MOD.updateLiveStats(); }, "neato");
		MOD.addActionButton(lumpGrid, "+100 Lumps", function () { Game.gainLumps(100); MOD.updateLiveStats(); }, "neato");
		MOD.addActionButton(lumpGrid, "Ripen Current Lump", function () {
			Game.computeLumpTimes();
			Game.lumpT = Date.now() - Game.lumpRipeAge - 1000;
			Game.Notify("Sugar lump ripened!", "Click your sugar lump to harvest it.", [29, 14], 3);
		});
		MOD.addActionButton(lumpGrid, "Reset Lump Refill", function () {
			Game.lumpRefill = 0;
			Game.Notify("Sugar lump refill cooldown reset!", "", [29, 14], 2);
		});
		body.appendChild(lumpGrid);

		const lumpTypeRow = document.createElement("div");
		lumpTypeRow.className = "cmm-btn-grid";
		[
			{ id: 0, label: "Normal Lump" },
			{ id: 1, label: "Bifurcated" },
			{ id: 2, label: "Golden Lump" },
			{ id: 3, label: "Meaty" },
			{ id: 4, label: "Caramelized" }
		].forEach(function (lt) {
			MOD.addActionButton(lumpTypeRow, lt.label, function () {
				Game.lumpCurrentType = lt.id;
				MOD.renderTab();
			}, Game.lumpCurrentType === lt.id ? "cmm-on" : "");
		});
		body.appendChild(lumpTypeRow);

		const hcGrid = document.createElement("div");
		hcGrid.className = "cmm-btn-grid";
		const grantHC = function (amount) {
			const target = (Game.heavenlyChips || 0) + amount;
			Game.cookiesReset += Game.HowManyCookiesReset(target) - Game.HowManyCookiesReset(Game.heavenlyChips || 0);
			Game.EarnHeavenlyChips(0, true);
			Game.recalculateGains = 1;
			MOD.updateLiveStats();
		};
		MOD.addActionButton(hcGrid, "+100 HC", function () { grantHC(100); });
		MOD.addActionButton(hcGrid, "+10K HC", function () { grantHC(10000); });
		MOD.addActionButton(hcGrid, "+1M HC", function () { grantHC(1000000); });
		MOD.addActionButton(hcGrid, "+1B HC", function () { grantHC(1000000000); });
		MOD.addActionButton(hcGrid, "Trigger Ascend", function () {
			MOD.togglePanel(false);
			Game.Ascend(1);
		}, "warning");
		body.appendChild(hcGrid);
	},

	renderSpawnersTab: function (body) {
		const MOD = this;

		this.addSectionTitle(body, "Spawn Shimmers");
		const shimGrid = document.createElement("div");
		shimGrid.className = "cmm-btn-grid";
		MOD.addActionButton(shimGrid, "Golden Cookie", function () {
			new Game.shimmer("golden", { noWrath: true });
		}, "neato");
		MOD.addActionButton(shimGrid, "5x Golden Cookies", function () {
			for (let i = 0; i < 5; i++) new Game.shimmer("golden", { noWrath: true });
		}, "neato");
		MOD.addActionButton(shimGrid, "Wrath Cookie", function () {
			new Game.shimmer("golden", { wrath: true });
		}, "warning");
		MOD.addActionButton(shimGrid, "Reindeer", function () {
			new Game.shimmer("reindeer");
		});
		body.appendChild(shimGrid);

		const forcedRow = document.createElement("div");
		forcedRow.className = "cmm-input-row";
		const forceSelect = document.createElement("select");
		forceSelect.className = "cmm-select";
		for (let i = 0; i < Game.goldenCookieChoices.length / 2; i++) {
			const opt = document.createElement("option");
			opt.value = Game.goldenCookieChoices[i * 2 + 1];
			opt.textContent = Game.goldenCookieChoices[i * 2];
			forceSelect.appendChild(opt);
		}
		forcedRow.appendChild(forceSelect);
		MOD.addActionButton(forcedRow, "Spawn Forced Effect", function () {
			const s = new Game.shimmer("golden");
			s.force = forceSelect.value;
		}, "neato");
		body.appendChild(forcedRow);

		this.addSectionTitle(body, "Combo Launchers");
		const comboGrid = document.createElement("div");
		comboGrid.className = "cmm-btn-grid";
		const grantBestBuildingSpecial = function (secs) {
			let best = Game.ObjectsById[0];
			for (let i = 1; i < Game.ObjectsById.length; i++) {
				if (Game.ObjectsById[i].amount > best.amount) best = Game.ObjectsById[i];
			}
			Game.gainBuff("building buff", secs, best.amount / 10 + 1, best.id);
		};
		MOD.addActionButton(comboGrid, "Classic Combo (Frenzy+BS+CF)", function () {
			Game.gainBuff("frenzy", 77, 7);
			grantBestBuildingSpecial(30);
			Game.gainBuff("click frenzy", 26, 777);
			MOD.logEvent("Launched Classic Combo");
			MOD.refreshActiveBuffsList();
		}, "neato");
		MOD.addActionButton(comboGrid, "Mega God Combo", function () {
			Game.gainBuff("frenzy", 77, 7);
			Game.gainBuff("blood frenzy", 12, 666);
			Game.gainBuff("dragonflight", 20, 1111);
			Game.gainBuff("click frenzy", 26, 777);
			grantBestBuildingSpecial(30);
			MOD.logEvent("Launched Mega God Combo");
			MOD.refreshActiveBuffsList();
		}, "warning");
		body.appendChild(comboGrid);

		this.addSectionTitle(body, "Instant Buffs");
		const buffGrid = document.createElement("div");
		buffGrid.className = "cmm-btn-grid";
		MOD.addActionButton(buffGrid, "Frenzy (7x, 77s)", function () { Game.gainBuff("frenzy", 77, 7); MOD.refreshActiveBuffsList(); }, "neato");
		MOD.addActionButton(buffGrid, "Click Frenzy (777x, 13s)", function () { Game.gainBuff("click frenzy", 13, 777); MOD.refreshActiveBuffsList(); }, "neato");
		MOD.addActionButton(buffGrid, "Elder Frenzy (666x, 6s)", function () { Game.gainBuff("blood frenzy", 6, 666); MOD.refreshActiveBuffsList(); }, "neato");
		MOD.addActionButton(buffGrid, "Dragon Harvest (15x, 60s)", function () { Game.gainBuff("dragon harvest", 60, 15); MOD.refreshActiveBuffsList(); }, "neato");
		MOD.addActionButton(buffGrid, "Dragonflight (1111x, 10s)", function () { Game.gainBuff("dragonflight", 10, 1111); MOD.refreshActiveBuffsList(); }, "neato");
		MOD.addActionButton(buffGrid, "Building Special (30s)", function () {
			let best = Game.ObjectsById[0];
			for (let i = 1; i < Game.ObjectsById.length; i++) {
				if (Game.ObjectsById[i].amount > best.amount) best = Game.ObjectsById[i];
			}
			const pow = best.amount / 10 + 1;
			Game.gainBuff("building buff", 30, pow, best.id);
			MOD.refreshActiveBuffsList();
		}, "neato");
		MOD.addActionButton(buffGrid, "Cookie Storm (7s)", function () { Game.gainBuff("cookie storm", 7, 7); MOD.refreshActiveBuffsList(); });
		MOD.addActionButton(buffGrid, "Sugar Frenzy (3x, 1h)", function () { Game.gainBuff("sugar frenzy", 3600, 3); MOD.refreshActiveBuffsList(); });
		MOD.addActionButton(buffGrid, "Clear Negative Buffs", function () {
			["Clot", "Cursed finger", "Haggler's misery", "Pixie misery", "Magic inept"].forEach(function (name) {
				Game.killBuff(name);
			});
			for (const k in Game.buffs) {
				const b = Game.buffs[k];
				if (b && ((b.multCpS && b.multCpS < 1) || (b.multClick && b.multClick < 1))) {
					Game.killBuff(k);
				}
			}
		});
		MOD.addActionButton(buffGrid, "Clear All Buffs", function () { Game.killBuffs(); MOD.refreshActiveBuffsList(); }, "warning");
		body.appendChild(buffGrid);

		this.addSectionTitle(body, "Active Buffs Monitor");
		const buffsBox = document.createElement("div");
		buffsBox.id = "cmmActiveBuffsBox";
		buffsBox.className = "cmm-box";
		body.appendChild(buffsBox);
		this.refreshActiveBuffsList(buffsBox);

		this.addSectionTitle(body, "Wrinklers");
		const wrinklerGrid = document.createElement("div");
		wrinklerGrid.className = "cmm-btn-grid";
		const spawnOneWrinkler = function (shiny) {
			const max = Game.getWrinklersMax();
			for (let i = 0; i < Game.wrinklers.length; i++) {
				const it = Game.wrinklers[i];
				if (it.phase === 0 && it.id < max) {
					const w = Game.SpawnWrinkler(it);
					if (w && shiny) w.type = 1;
					return Boolean(w);
				}
			}
			return false;
		};
		MOD.addActionButton(wrinklerGrid, "Spawn Wrinkler", function () { spawnOneWrinkler(false); });
		MOD.addActionButton(wrinklerGrid, "Spawn Shiny Wrinkler", function () { spawnOneWrinkler(true); }, "neato");
		MOD.addActionButton(wrinklerGrid, "Fill All Wrinklers", function () {
			while (spawnOneWrinkler(false)) {}
		});
		MOD.addActionButton(wrinklerGrid, "Pop Normal Only", function () {
			for (let i = 0; i < Game.wrinklers.length; i++) {
				if (Game.wrinklers[i].phase > 0 && Game.wrinklers[i].type !== 1) Game.wrinklers[i].hp = 0;
			}
		});
		MOD.addActionButton(wrinklerGrid, "Pop All Wrinklers", function () {
			Game.CollectWrinklers();
		}, "warning");
		body.appendChild(wrinklerGrid);
	},

	refreshActiveBuffsList: function (boxEl) {
		const MOD = this;
		const box = boxEl || l("cmmActiveBuffsBox");
		if (!box) return;
		const keys = Object.keys(Game.buffs || {});
		if (keys.length === 0) {
			box.innerHTML = `<span class="cmm-row-desc">No active buffs right now.</span>`;
			return;
		}
		box.innerHTML = "";
		keys.forEach(function (k) {
			const b = Game.buffs[k];
			if (!b) return;
			const secs = Math.max(0, Math.ceil(b.time / Game.fps));
			const item = document.createElement("div");
			item.className = "cmm-buff-item";

			const lbl = document.createElement("span");
			lbl.innerHTML = `<b>${b.dname || b.name}</b> — ${secs}s left`;

			const actions = document.createElement("span");
			actions.style.display = "inline-flex";
			actions.style.gap = "4px";
			MOD.addActionButton(actions, "+60s", function () {
				b.time += 60 * Game.fps;
				b.maxTime = Math.max(b.maxTime, b.time);
				MOD.refreshActiveBuffsList();
			}, "neato");
			MOD.addActionButton(actions, "x", function () {
				Game.killBuff(k);
			}, "warning");

			item.appendChild(lbl);
			item.appendChild(actions);
			box.appendChild(item);
		});
	},

	renderMinigamesTab: function (body) {
		const MOD = this;

		this.addSectionTitle(body, "Grimoire & FtHoF Predictor");
		const fthofBox = document.createElement("div");
		fthofBox.id = "cmmFthofBox";
		fthofBox.className = "cmm-box";
		body.appendChild(fthofBox);
		this.refreshFthofBox(fthofBox);

		const grimGrid = document.createElement("div");
		grimGrid.className = "cmm-btn-grid";
		MOD.addActionButton(grimGrid, "Refill Magic", function () {
			const wiz = Game.Objects["Wizard tower"];
			if (wiz && wiz.minigameLoaded && wiz.minigame) {
				wiz.minigame.magic = wiz.minigame.magicM;
				Game.Notify("Magic refilled!", "", [17, 11], 2);
			} else {
				Game.Notify("Grimoire not unlocked!", "Level up Wizard Towers to lvl 1+.", [17, 11], 3);
			}
		}, "neato");
		MOD.addActionButton(grimGrid, "Cast Free FtHoF", function () {
			const wiz = Game.Objects["Wizard tower"];
			if (wiz && wiz.minigameLoaded && wiz.minigame) {
				const M = wiz.minigame;
				M.castSpell(M.spells["hand of fate"], { cost: 0 });
				MOD.refreshFthofBox();
			} else {
				Game.Notify("Grimoire not unlocked!", "Level up Wizard Towers to lvl 1+.", [17, 11], 3);
			}
		});
		MOD.addActionButton(grimGrid, "Cast Free FtHoF (No Backfire)", function () {
			const wiz = Game.Objects["Wizard tower"];
			if (wiz && wiz.minigameLoaded && wiz.minigame) {
				const M = wiz.minigame;
				M.castSpell(M.spells["hand of fate"], { cost: 0, failChanceSet: 0 });
				MOD.refreshFthofBox();
			} else {
				Game.Notify("Grimoire not unlocked!", "Level up Wizard Towers to lvl 1+.", [17, 11], 3);
			}
		}, "neato");
		body.appendChild(grimGrid);

		this.addSectionTitle(body, "Garden");
		const gardenStatusBox = document.createElement("div");
		gardenStatusBox.id = "cmmGardenStatusBox";
		gardenStatusBox.className = "cmm-box";
		body.appendChild(gardenStatusBox);
		this.refreshGardenStatus(gardenStatusBox);

		const gardenGrid = document.createElement("div");
		gardenGrid.className = "cmm-btn-grid";
		MOD.addActionButton(gardenGrid, "Force Tick", function () {
			const farm = Game.Objects["Farm"];
			if (farm && farm.minigameLoaded && farm.minigame) {
				farm.minigame.nextStep = Date.now() - 1000;
				Game.Notify("Garden tick triggered!", "", [2, 20], 2);
			} else {
				Game.Notify("Garden not unlocked!", "Level up Farms to lvl 1+.", [2, 20], 3);
			}
		});
		MOD.addActionButton(gardenGrid, "Harvest All Mature", function () {
			const farm = Game.Objects["Farm"];
			if (farm && farm.minigameLoaded && farm.minigame) {
				farm.minigame.harvestAll(0, 1, 1);
			} else {
				Game.Notify("Garden not unlocked!", "Level up Farms to lvl 1+.", [2, 20], 3);
			}
		}, "neato");
		MOD.addActionButton(gardenGrid, "Toggle Freeze", function () {
			const farm = Game.Objects["Farm"];
			if (farm && farm.minigameLoaded && farm.minigame) {
				farm.minigame.freeze = farm.minigame.freeze ? 0 : 1;
				farm.minigame.toCompute = true;
				Game.Notify("Garden " + (farm.minigame.freeze ? "frozen" : "unfrozen") + "!", "", [2, 20], 2);
			} else {
				Game.Notify("Garden not unlocked!", "Level up Farms to lvl 1+.", [2, 20], 3);
			}
		});
		MOD.addActionButton(gardenGrid, "Reset Soil Cooldown", function () {
			const farm = Game.Objects["Farm"];
			if (farm && farm.minigameLoaded && farm.minigame) {
				farm.minigame.nextSoil = Date.now();
				Game.Notify("Soil cooldown reset!", "", [2, 20], 2);
			} else {
				Game.Notify("Garden not unlocked!", "Level up Farms to lvl 1+.", [2, 20], 3);
			}
		});
		MOD.addActionButton(gardenGrid, "Unlock All Seeds", function () {
			const farm = Game.Objects["Farm"];
			if (farm && farm.minigameLoaded && farm.minigame) {
				for (const k in farm.minigame.plants) {
					farm.minigame.unlockSeed(farm.minigame.plants[k]);
				}
				Game.Notify("All Garden seeds unlocked!", "", [2, 20], 3);
			} else {
				Game.Notify("Garden not unlocked!", "Level up Farms to lvl 1+.", [2, 20], 3);
			}
		}, "neato");
		body.appendChild(gardenGrid);

		const gardenSeedRow = document.createElement("div");
		gardenSeedRow.className = "cmm-input-row";
		const seedSelect = document.createElement("select");
		seedSelect.className = "cmm-select";
		const farmObj = Game.Objects["Farm"];
		if (farmObj && farmObj.minigameLoaded && farmObj.minigame && farmObj.minigame.plantsById) {
			farmObj.minigame.plantsById.forEach(function (p) {
				const opt = document.createElement("option");
				opt.value = p.id;
				opt.textContent = p.name;
				seedSelect.appendChild(opt);
			});
		} else {
			const opt = document.createElement("option");
			opt.value = "0";
			opt.textContent = "Unlock Garden (Farm lvl 1+)";
			seedSelect.appendChild(opt);
		}
		gardenSeedRow.appendChild(seedSelect);
		MOD.addActionButton(gardenSeedRow, "Fill Empty Plot (Free)", function () {
			const farm = Game.Objects["Farm"];
			if (!farm || !farm.minigameLoaded || !farm.minigame) {
				Game.Notify("Garden not unlocked!", "Level up Farms to lvl 1+.", [2, 20], 3);
				return;
			}
			const M = farm.minigame;
			const seedId = parseInt(seedSelect.value, 10) || 0;
			let planted = 0;
			for (let y = 0; y < 6; y++) {
				for (let x = 0; x < 6; x++) {
					if (M.isTileUnlocked(x, y) && M.plot[y][x][0] === 0) {
						M.plot[y][x] = [seedId + 1, 0];
						planted++;
					}
				}
			}
			M.toRebuild = true;
			M.toCompute = true;
			MOD.refreshGardenStatus();
			Game.Notify("Garden filled!", `Planted ${planted} tiles.`, [2, 20], 2);
		}, "neato");
		body.appendChild(gardenSeedRow);

		const soilRow = document.createElement("div");
		soilRow.className = "cmm-btn-grid";
		if (farmObj && farmObj.minigameLoaded && farmObj.minigame && farmObj.minigame.soilsById) {
			const M = farmObj.minigame;
			M.soilsById.forEach(function (soil) {
				MOD.addActionButton(soilRow, soil.name, function () {
					M.soil = soil.id;
					M.nextSoil = Date.now();
					M.toCompute = true;
					MOD.renderTab();
				}, M.soil === soil.id ? "cmm-on" : "");
			});
			body.appendChild(soilRow);
		}

		this.addSectionTitle(body, "Stock Market & Pantheon");
		const stockGrid = document.createElement("div");
		stockGrid.className = "cmm-btn-grid";
		MOD.addActionButton(stockGrid, "Max Brokers", function () {
			const bank = Game.Objects["Bank"];
			if (bank && bank.minigameLoaded && bank.minigame) {
				bank.minigame.brokers = bank.minigame.getMaxBrokers();
				Game.Notify("Stockbrokers maxed!", "", [15, 33], 2);
			} else {
				Game.Notify("Stock Market not unlocked!", "Level up Banks to lvl 1+.", [15, 33], 3);
			}
		});
		MOD.addActionButton(stockGrid, "Max Office Level", function () {
			const bank = Game.Objects["Bank"];
			if (bank && bank.minigameLoaded && bank.minigame) {
				bank.minigame.officeLevel = bank.minigame.offices.length - 1;
				Game.Win("Pyramid scheme");
				Game.Notify("Offices maxed!", "", [15, 33], 2);
			} else {
				Game.Notify("Stock Market not unlocked!", "Level up Banks to lvl 1+.", [15, 33], 3);
			}
		}, "neato");
		MOD.addActionButton(stockGrid, "Force Market Tick", function () {
			const bank = Game.Objects["Bank"];
			if (bank && bank.minigameLoaded && bank.minigame) {
				bank.minigame.tick();
				Game.Notify("Market ticked!", "", [15, 33], 2);
			} else {
				Game.Notify("Stock Market not unlocked!", "Level up Banks to lvl 1+.", [15, 33], 3);
			}
		});
		MOD.addActionButton(stockGrid, "+$1M Stock Profit", function () {
			const bank = Game.Objects["Bank"];
			if (bank && bank.minigameLoaded && bank.minigame) {
				bank.minigame.profit += 1000000;
				if (bank.minigame.profit > 0) Game.Win("Initial public offering");
				if (bank.minigame.profit >= 10000000) Game.Win("Liquid assets");
				if (bank.minigame.profit >= 31536000) Game.Win("Gaseous assets");
				Game.Notify("Stock profit +$1M!", "", [15, 33], 2);
			} else {
				Game.Notify("Stock Market not unlocked!", "Level up Banks to lvl 1+.", [15, 33], 3);
			}
		}, "neato");
		MOD.addActionButton(stockGrid, "Pantheon: Refill Swaps", function () {
			const temple = Game.Objects["Temple"];
			if (temple && temple.minigameLoaded && temple.minigame) {
				temple.minigame.swaps = 3;
				temple.minigame.swapT = Date.now();
				Game.Notify("Pantheon swaps refilled!", "", [22, 18], 2);
			} else {
				Game.Notify("Pantheon not unlocked!", "Level up Temples to lvl 1+.", [22, 18], 3);
			}
		});
		body.appendChild(stockGrid);

		const marketBox = document.createElement("div");
		marketBox.id = "cmmMarketBox";
		marketBox.className = "cmm-box";
		body.appendChild(marketBox);
		this.refreshMarketBox(marketBox);
	},

	refreshGardenStatus: function (boxEl) {
		const box = boxEl || l("cmmGardenStatusBox");
		if (!box) return;
		const farm = Game.Objects["Farm"];
		if (!farm || !farm.minigameLoaded || !farm.minigame) {
			box.innerHTML = `<span class="cmm-row-desc">Garden not unlocked yet (level up Farms to level 1+).</span>`;
			return;
		}
		const M = farm.minigame;
		let unlocked = 0, planted = 0, mature = 0;
		for (let y = 0; y < 6; y++) {
			for (let x = 0; x < 6; x++) {
				if (M.isTileUnlocked(x, y)) unlocked++;
				const t = M.plot[y][x];
				if (t[0] >= 1) {
					planted++;
					const pl = M.plantsById[t[0] - 1];
					if (pl && t[1] >= pl.mature) mature++;
				}
			}
		}
		const soilObj = M.soilsById && M.soilsById[M.soil];
		box.innerHTML = `Plots: <b>${planted}/${unlocked}</b> | Mature: <b>${mature}</b> | Soil: <b>${soilObj ? soilObj.name : "—"}</b> | State: <b>${M.freeze ? '<span style="color:#7dcfff;">FROZEN</span>' : '<span style="color:#4ade80;">GROWING</span>'}</b>`;
	},

	refreshMarketBox: function (boxEl) {
		const MOD = this;
		const box = boxEl || l("cmmMarketBox");
		if (!box) return;
		const bank = Game.Objects["Bank"];
		if (!bank || !bank.minigameLoaded || !bank.minigame) {
			box.innerHTML = `<span class="cmm-row-desc">Stock Market not unlocked yet (level up Banks to level 1+).</span>`;
			return;
		}
		const M = bank.minigame;
		const modeNames = [
			["Stable", "cmm-mode-flat"],
			["Slow Rise", "cmm-mode-up"],
			["Slow Fall", "cmm-mode-down"],
			["Fast Rise", "cmm-mode-up"],
			["Fast Fall", "cmm-mode-down"],
			["Chaotic", "cmm-mode-chaos"]
		];
		const table = document.createElement("table");
		table.className = "cmm-market-table";
		table.innerHTML = `<thead><tr><th>Stock</th><th>Price</th><th>Rest</th><th>Trend</th><th>Owned</th><th>Actions</th></tr></thead><tbody></tbody>`;
		const tbody = table.querySelector("tbody");
		for (let i = 0; i < M.goodsById.length; i++) {
			const g = M.goodsById[i];
			if (!g || !g.active) continue;
			const rest = M.getRestingVal(i);
			const maxS = M.getGoodMaxStock(g);
			const mInfo = modeNames[g.mode] || ["?", "cmm-mode-flat"];
			const tr = document.createElement("tr");
			tr.innerHTML = `<td><b>${g.symbol}</b></td><td>$${g.val.toFixed(1)}</td><td>$${rest.toFixed(0)}</td><td class="${mInfo[1]}">${mInfo[0]}</td><td>${g.stock}/${maxS}</td><td class="cmm-mkt-acts"></td>`;
			const acts = tr.querySelector(".cmm-mkt-acts");
			acts.style.display = "flex";
			acts.style.gap = "3px";
			MOD.addActionButton(acts, "Buy", function () {
				M.buyGood(i, maxS - g.stock);
				MOD.refreshMarketBox();
			}, "neato");
			MOD.addActionButton(acts, "Sell", function () {
				M.sellGood(i, g.stock);
				MOD.refreshMarketBox();
			}, "warning");
			tbody.appendChild(tr);
		}
		box.innerHTML = `<div style="margin-bottom:4px;color:#7dcfff;font-size:11px;"><b>Live Portfolio</b> — All-time Profit: <b>$${Beautify(M.profit, 1)}</b></div>`;
		box.appendChild(table);
	},

	refreshFthofBox: function (boxEl) {
		const box = boxEl || l("cmmFthofBox");
		if (!box) return;
		const wiz = Game.Objects["Wizard tower"];
		if (!wiz || !wiz.minigameLoaded || !wiz.minigame) {
			box.innerHTML = `<span class="cmm-row-desc">Grimoire not unlocked yet (level up Wizard Towers to level 1+).</span>`;
			return;
		}
		const M = wiz.minigame;
		const gcCount = Game.shimmerTypes && Game.shimmerTypes["golden"] ? Game.shimmerTypes["golden"].n : 0;
		const onSeasonNow = Game.season === "easter" || Game.season === "valentines";
		let html = `<div style="margin-bottom:4px;color:#7dcfff;"><b>Force the Hand of Fate — Next 5 Casts</b> (Total: ${M.spellsCastTotal} | GC penalty: +${gcCount * 15}%)</div>`;
		for (let offset = 0; offset < 5; offset++) {
			const n = M.spellsCastTotal + offset;
			const actual = this.predictFthofAt(n);
			const altSeason = this.predictFthofAt(n, undefined, onSeasonNow ? "" : "easter");
			const statusColor = actual.backfire ? "#fb7185" : "#4ade80";
			const pct = Math.round(actual.failChance * 100);
			html += `<div style="font-size:11.5px;padding:2px 0;">
				<b>#${offset + 1}:</b> <span style="color:${statusColor};"><b>${actual.result}</b></span>
				<span style="color:#94a3b8;">(${actual.backfire ? "Backfire" : "OK"}, ${pct}% fail | ${onSeasonNow ? "Off-Season" : "Easter/Val"}: <b>${altSeason.result}</b>)</span>
			</div>`;
		}
		box.innerHTML = html;
	},

	renderWorldTab: function (body) {
		const MOD = this;

		this.addSectionTitle(body, "Seasons");
		const seasonGrid = document.createElement("div");
		seasonGrid.className = "cmm-btn-grid";
		const setSeason = function (key) {
			Game.season = key;
			Game.seasonT = key ? Game.getSeasonDuration() : 0;
			Game.upgradesToRebuild = 1;
			Game.recalculateGains = 1;
			MOD.renderTab();
		};
		MOD.addActionButton(seasonGrid, "None", function () { setSeason(""); }, Game.season === "" ? "cmm-on" : "");
		Object.keys(Game.seasons).forEach(function (key) {
			MOD.addActionButton(seasonGrid, Game.seasons[key].name, function () { setSeason(key); }, Game.season === key ? "cmm-on" : "");
		});
		MOD.addActionButton(seasonGrid, "Eternal Seasons", function () {
			const u = Game.Upgrades["Eternal seasons"];
			if (u) {
				if (u.bought) u.lose(); else u.earn();
				MOD.renderTab();
			}
		}, Game.Has("Eternal seasons") ? "cmm-on" : "");
		body.appendChild(seasonGrid);

		this.addSectionTitle(body, "Grandmapocalypse & Specials");
		const elderGrid = document.createElement("div");
		elderGrid.className = "cmm-btn-grid";
		[
			{ lvl: 0, label: "Stage 0 (Appeased)" },
			{ lvl: 1, label: "Stage 1 (Awoken)" },
			{ lvl: 2, label: "Stage 2 (Displeased)" },
			{ lvl: 3, label: "Stage 3 (Angered)" }
		].forEach(function (st) {
			MOD.addActionButton(elderGrid, st.label, function () {
				Game.elderWrath = st.lvl;
				Game.elderWrathD = 0;
				Game.recalculateGains = 1;
				MOD.renderTab();
			}, Game.elderWrath === st.lvl ? "cmm-on" : "");
		});
		body.appendChild(elderGrid);

		const specialGrid = document.createElement("div");
		specialGrid.className = "cmm-btn-grid";
		MOD.addActionButton(specialGrid, "Max Santa & Dragon", function () {
			Game.MaxSpecials();
			Game.recalculateGains = 1;
			Game.Notify("Specials maxed!", "Santa & Krumblor set to max level.", [25, 12], 3);
			MOD.renderTab();
		}, "neato");
		MOD.addActionButton(specialGrid, "Unlock Season Switcher", function () {
			Game.Unlock("Season switcher");
			Game.Upgrades["Season switcher"].earn();
		});
		body.appendChild(specialGrid);

		this.addSectionTitle(body, "Dragon Auras (No Sacrifice)");
		const auraRow = document.createElement("div");
		auraRow.className = "cmm-input-row";
		const makeAuraSelect = function (currentId, onSelect) {
			const sel = document.createElement("select");
			sel.className = "cmm-select";
			Object.keys(Game.dragonAuras).forEach(function (id) {
				const aura = Game.dragonAuras[id];
				const opt = document.createElement("option");
				opt.value = aura.id;
				opt.textContent = aura.dname || aura.name;
				if (parseInt(currentId, 10) === aura.id) opt.selected = true;
				sel.appendChild(opt);
			});
			AddEvent(sel, "change", function (e) {
				onSelect(parseInt(e.target.value, 10) || 0);
				Game.recalculateGains = 1;
			});
			return sel;
		};
		const lbl1 = document.createElement("span");
		lbl1.textContent = "Slot 1:";
		auraRow.appendChild(lbl1);
		auraRow.appendChild(makeAuraSelect(Game.dragonAura, function (val) { Game.dragonAura = val; }));
		const lbl2 = document.createElement("span");
		lbl2.textContent = "Slot 2:";
		auraRow.appendChild(lbl2);
		auraRow.appendChild(makeAuraSelect(Game.dragonAura2, function (val) { Game.dragonAura2 = val; }));
		body.appendChild(auraRow);

		this.addSectionTitle(body, "Buildings Control");
		const bldRow = document.createElement("div");
		bldRow.className = "cmm-input-row";
		const bldSelect = document.createElement("select");
		bldSelect.className = "cmm-select";
		const allOpt = document.createElement("option");
		allOpt.value = "ALL";
		allOpt.textContent = "All Buildings";
		bldSelect.appendChild(allOpt);
		Game.ObjectsById.forEach(function (obj) {
			const opt = document.createElement("option");
			opt.value = String(obj.id);
			opt.textContent = `${obj.dname || obj.name} (${obj.amount})`;
			bldSelect.appendChild(opt);
		});
		bldRow.appendChild(bldSelect);

		const modifyBuildings = function (addAmount, addLevel, setLevel10) {
			const target = bldSelect.value;
			const list = target === "ALL" ? Game.ObjectsById : [Game.ObjectsById[parseInt(target, 10)]];
			list.forEach(function (obj) {
				if (!obj) return;
				if (addAmount) {
					obj.amount = Math.max(0, obj.amount + addAmount);
					obj.bought = Math.max(0, obj.bought + addAmount);
					obj.highest = Math.max(obj.highest, obj.amount);
					Game.BuildingsOwned = Math.max(0, Game.BuildingsOwned + addAmount);
					if (obj.id !== 0 && l("row" + obj.id)) {
						if (obj.amount > 0) l("row" + obj.id).classList.add("enabled");
					}
				}
				if (addLevel) {
					obj.level += addLevel;
				}
				if (setLevel10 && obj.level < 10) {
					obj.level = 10;
				}
				if (obj.level >= 10 && obj.levelAchiev10) Game.Win(obj.levelAchiev10.name);
				if (obj.minigame && obj.minigame.onLevel) obj.minigame.onLevel(obj.level);
				obj.refresh();
			});
			if (addLevel || setLevel10) Game.LoadMinigames();
			Game.recalculateGains = 1;
			Game.storeToRefresh = 1;
			MOD.renderTab();
		};

		MOD.addActionButton(bldRow, "+10", function () { modifyBuildings(10, 0, false); }, "neato");
		MOD.addActionButton(bldRow, "+100", function () { modifyBuildings(100, 0, false); }, "neato");
		MOD.addActionButton(bldRow, "Lvl +1", function () { modifyBuildings(0, 1, false); });
		MOD.addActionButton(bldRow, "Lvl 10", function () { modifyBuildings(0, 0, true); });
		body.appendChild(bldRow);
	},

	renderDevTab: function (body) {
		const MOD = this;

		this.addSectionTitle(body, "Upgrades & Achievements");
		const unlockGrid = document.createElement("div");
		unlockGrid.className = "cmm-btn-grid";
		MOD.addActionButton(unlockGrid, "Unlock All Store Upgrades", function () {
			for (const i in Game.Upgrades) {
				const u = Game.Upgrades[i];
				if (u.pool !== "debug" && u.pool !== "toggle" && u.pool !== "unused") {
					u.unlocked = 1;
				}
			}
			Game.upgradesToRebuild = 1;
		});
		MOD.addActionButton(unlockGrid, "Buy All Upgrades", function () {
			Game.SetAllUpgrades(1);
		}, "neato");
		MOD.addActionButton(unlockGrid, "Unlock All Achievements", function () {
			Game.SetAllAchievs(1);
		}, "neato");
		MOD.addActionButton(unlockGrid, "Get All Debug Upgrades", function () {
			Game.GetAllDebugs();
		});
		MOD.addActionButton(unlockGrid, "Toggle 'Cheated Cookies'", function () {
			const ach = Game.Achievements["Cheated cookies taste awful"];
			if (ach) {
				if (ach.won) Game.RemoveAchiev(ach.name);
				else Game.Win(ach.name);
				MOD.renderTab();
			}
		}, Game.HasAchiev("Cheated cookies taste awful") ? "cmm-on" : "");
		body.appendChild(unlockGrid);

		this.addSectionTitle(body, "Save & Built-in Dev Tools");
		const devGrid = document.createElement("div");
		devGrid.className = "cmm-btn-grid";
		MOD.addActionButton(devGrid, "Export Save", function () { Game.ExportSave(); });
		MOD.addActionButton(devGrid, "Import Save", function () { Game.ImportSave(); });
		MOD.addActionButton(devGrid, "Toggle OpenSesame Panel", function () {
			if (!Game.sesame) {
				Game.OpenSesame();
			} else {
				const dbg = l("debug");
				if (dbg) dbg.style.display = dbg.style.display === "none" ? "block" : "none";
			}
		});
		MOD.addActionButton(devGrid, "Ruin The Fun", function () {
			Game.Prompt(
				`<id ConfirmRuinFun><h3>Ruin The Fun?</h3><div class="block">This unlocks almost everything and grants massive cookies. Continue?</div>`,
				[
					["Yes", "Game.RuinTheFun();Game.ClosePrompt();"],
					["Cancel", "Game.ClosePrompt();"]
				]
			);
		}, "warning");
		body.appendChild(devGrid);

		this.addSectionTitle(body, "Mod Profiles & Presets");
		const presetGrid = document.createElement("div");
		presetGrid.className = "cmm-btn-grid";
		const applyPreset = function (name, overrides) {
			MOD.state = Object.assign({}, MOD.state, overrides);
			MOD.syncAutoClicker();
			MOD.updateToggleButtonBadge();
			MOD.applyAppearance();
			Game.recalculateGains = 1;
			MOD.logEvent(`Applied preset: ${name}`);
			MOD.renderTab();
		};
		MOD.addActionButton(presetGrid, "Idle Chill", function () {
			applyPreset("Idle Chill", {
				autoClick: false, autoGolden: true, skipWrath: true, autoStormDrops: true,
				autoReindeer: true, autoFortune: true, autoWrinkler: true, wrinklerOnlyWhenFull: true,
				autoHarvestGarden: true, autoStockTrader: true, smartStockMode: true,
				autoBuyUpgrades: true, autoBuyBuildings: true, bankReserveSecs: 6000, cpsMult: 1, clickMult: 1
			});
		});
		MOD.addActionButton(presetGrid, "Combo Hunter", function () {
			applyPreset("Combo Hunter", {
				autoClick: true, autoClickCps: 50, autoGolden: true, skipWrath: true, autoStormDrops: true,
				autoReindeer: true, autoFortune: true, autoFreezeGardenMature: true, autoHarvestGarden: false,
				autoFthofGood: true, autoBuyUpgrades: false, autoBuyBuildings: false, bankReserveSecs: 42000
			});
		}, "neato");
		MOD.addActionButton(presetGrid, "Full Auto", function () {
			applyPreset("Full Auto", {
				autoClick: true, autoClickCps: 50, autoGolden: true, skipWrath: true, autoStormDrops: true,
				autoReindeer: true, autoFortune: true, autoWrinkler: true, wrinklerOnlyWhenFull: false,
				autoHarvestGarden: true, autoFreezeGardenMature: false, autoStockTrader: true, smartStockMode: true,
				autoFthofGood: true, autoBuyUpgrades: true, autoBuyTechUpgrades: true, autoBuyBuildings: true,
				bankReserveSecs: 0
			});
		}, "neato");
		MOD.addActionButton(presetGrid, "Export Config", function () {
			Game.Prompt(
				`<h3>Export Mod Config</h3><textarea id="cmmCfgArea" style="width:100%;height:120px;background:#12141c;color:#e2e8f0;border:1px solid #333b54;">${MOD.save().replace(/</g, "&lt;")}</textarea>`,
				[["Close", "Game.ClosePrompt();"]]
			);
		});
		MOD.addActionButton(presetGrid, "Import Config", function () {
			Game.Prompt(
				`<h3>Import Mod Config</h3><textarea id="cmmCfgImport" style="width:100%;height:120px;background:#12141c;color:#e2e8f0;border:1px solid #333b54;" placeholder="Paste exported JSON..."></textarea>`,
				[
					["Load", "var el=l('cmmCfgImport');if(el&&Game.mods['cookie mod menu']){Game.mods['cookie mod menu'].load(el.value);}Game.ClosePrompt();"],
					["Cancel", "Game.ClosePrompt();"]
				]
			);
		});
		body.appendChild(presetGrid);

		this.addSectionTitle(body, "Mod Menu Settings");
		const hkRow = document.createElement("div");
		hkRow.className = "cmm-row";
		hkRow.innerHTML = `
			<div class="cmm-row-info">
				<div class="cmm-row-label">Toggle Hotkey (Current: <b>${MOD.state.hotkey}</b>)</div>
				<div class="cmm-row-desc">Click Rebind and press any key (Esc cancels).</div>
			</div>
		`;
		MOD.addActionButton(hkRow, MOD.capturingKey ? "Press any key..." : "Rebind Key", function () {
			MOD.capturingKey = true;
			MOD.renderTab();
		}, MOD.capturingKey ? "cmm-on" : "neato");
		body.appendChild(hkRow);

		const opRow = document.createElement("div");
		opRow.className = "cmm-row";
		opRow.innerHTML = `
			<div class="cmm-row-info">
				<div class="cmm-row-label">Panel Opacity</div>
				<div class="cmm-row-desc">Make the panel translucent while keeping it open.</div>
			</div>
			<div class="cmm-slider-wrap">
				<input type="range" min="55" max="100" value="${MOD.state.opacity}">
				<span class="cmm-pill">${MOD.state.opacity}%</span>
			</div>
		`;
		body.appendChild(opRow);
		const opSlider = opRow.querySelector("input");
		const opVal = opRow.querySelector(".cmm-pill");
		AddEvent(opSlider, "input", function (e) {
			const val = parseInt(e.target.value, 10) || 95;
			MOD.state.opacity = val;
			opVal.textContent = val + "%";
			MOD.applyAppearance();
		});

		this.addToggleRow(body, "Compact Mode", "Hide option descriptions to fit more controls on screen.", "compactMode", function () {
			MOD.applyAppearance();
		});

		const resetGrid = document.createElement("div");
		resetGrid.className = "cmm-btn-grid";
		MOD.addActionButton(resetGrid, "Reset Panel Position", function () {
			MOD.state.posX = null;
			MOD.state.posY = null;
			const p = l("cmmPanel");
			if (p) {
				p.style.left = "52px";
				p.style.top = "52px";
			}
		});
		MOD.addActionButton(resetGrid, "Reset Mod Settings", function () {
			MOD.state = Object.assign({}, MOD.defaults);
			MOD.syncAutoClicker();
			MOD.updateToggleButtonBadge();
			MOD.applyAppearance();
			Game.recalculateGains = 1;
			MOD.renderTabs();
			MOD.renderTab();
		}, "warning");
		body.appendChild(resetGrid);
	}
});
