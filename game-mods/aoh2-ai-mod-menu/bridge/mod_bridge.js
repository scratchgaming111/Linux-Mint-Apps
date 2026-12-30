// Age of History II Live Mod Bridge (Nashorn / Java 8)
// Runs inside the game JVM on http://127.0.0.1:47202

(function () {
    var HttpServer = Java.type("com.sun.net.httpserver.HttpServer");
    var InetSocketAddress = Java.type("java.net.InetSocketAddress");
    var Executors = Java.type("java.util.concurrent.Executors");
    var ThreadFactory = Java.type("java.util.concurrent.ThreadFactory");
    var DaemonThread = Java.type("java.lang.Thread");
    var CountDownLatch = Java.type("java.util.concurrent.CountDownLatch");
    var TimeUnit = Java.type("java.util.concurrent.TimeUnit");
    var Runnable = Java.type("java.lang.Runnable");
    var JString = Java.type("java.lang.String");
    var JClass = Java.type("java.lang.Class");
    var JBoolean = Java.type("java.lang.Boolean");
    var JInteger = Java.type("java.lang.Integer");
    var JLong = Java.type("java.lang.Long");
    var JFloat = Java.type("java.lang.Float");
    var JDouble = Java.type("java.lang.Double");
    var JShort = Java.type("java.lang.Short");
    var JByte = Java.type("java.lang.Byte");
    var JObjectArray = Java.type("java.lang.Object[]");
    var InputStreamReader = Java.type("java.io.InputStreamReader");
    var BufferedReader = Java.type("java.io.BufferedReader");
    var StandardCharsets = Java.type("java.nio.charset.StandardCharsets");

    var Gdx = Java.type("com.badlogic.gdx.Gdx");
    var CFG = null;
    var GameCalendar = null;
    var Commands = null;
    var DiplomacyManager = null;
    var MenuPeaceTreatyResponse = null;
    var RTS = null;

    var PORT = 47202;
    var BRIDGE_VERSION = "2.0";
    var fieldCache = {};
    var methodCache = {};

    var autoRejectPeace = true;
    var peaceOffersRejected = 0;
    var lastRejectedPeaceFrom = "";
    var wasRtsRunning = false;
    var autoRejectInFlight = false;

    function findField(cls, name) {
        var key = String(cls.getName()) + "#" + name;
        if (fieldCache[key]) return fieldCache[key];
        var cur = cls;
        while (cur) {
            try {
                var f = cur.getDeclaredField(name);
                f.setAccessible(true);
                fieldCache[key] = f;
                return f;
            } catch (e) {
                cur = cur.getSuperclass();
            }
        }
        throw new Error("Field not found: " + key);
    }

    function findMethods(cls, name) {
        var key = String(cls.getName()) + "#" + name;
        if (methodCache[key]) return methodCache[key];
        var list = [];
        var cur = cls;
        while (cur) {
            var declared = cur.getDeclaredMethods();
            for (var i = 0; i < declared.length; i++) {
                var m = declared[i];
                if (String(m.getName()) === name) {
                    m.setAccessible(true);
                    list.push(m);
                }
            }
            cur = cur.getSuperclass();
        }
        methodCache[key] = list;
        return list;
    }

    function coerceValue(val, targetType) {
        if (val === null || val === undefined) return null;
        var tn = String(targetType.getName());
        if (tn === "boolean" || tn === "java.lang.Boolean") return JBoolean.valueOf(Boolean(val));
        if (tn === "int" || tn === "java.lang.Integer") return JInteger.valueOf(Math.round(Number(val)));
        if (tn === "long" || tn === "java.lang.Long") return JLong.valueOf(Math.round(Number(val)));
        if (tn === "float" || tn === "java.lang.Float") return JFloat.valueOf(Number(val));
        if (tn === "double" || tn === "java.lang.Double") return JDouble.valueOf(Number(val));
        if (tn === "short" || tn === "java.lang.Short") return JShort.valueOf(Math.round(Number(val)));
        if (tn === "byte" || tn === "java.lang.Byte") return JByte.valueOf(Math.round(Number(val)));
        if (tn === "java.lang.String") return new JString(String(val));
        return val;
    }

    function pickMethod(methods, args) {
        var matches = [];
        for (var i = 0; i < methods.length; i++) {
            if (methods[i].getParameterCount() === args.length) {
                matches.push(methods[i]);
            }
        }
        if (matches.length === 0) return null;
        if (matches.length === 1) return matches[0];
        for (var j = 0; j < matches.length; j++) {
            var ptypes = matches[j].getParameterTypes();
            var ok = true;
            for (var k = 0; k < args.length; k++) {
                var tn = String(ptypes[k].getName());
                var a = args[k];
                if (typeof a === "string" || (a instanceof JString)) {
                    if (tn !== "java.lang.String" && tn !== "java.lang.Object" && tn !== "java.lang.CharSequence") { ok = false; break; }
                } else if (typeof a === "boolean") {
                    if (tn !== "boolean" && tn !== "java.lang.Boolean") { ok = false; break; }
                } else if (typeof a === "number") {
                    if (tn !== "int" && tn !== "long" && tn !== "float" && tn !== "double" && tn !== "short" && tn !== "byte") { ok = false; break; }
                }
            }
            if (ok) return matches[j];
        }
        return matches[0];
    }

    function gf(target, name) {
        if (!target) return null;
        var isCls = (target instanceof JClass);
        var cls = isCls ? target : target.getClass();
        var f = findField(cls, name);
        return f.get(isCls ? null : target);
    }

    function sf(target, name, val) {
        if (!target) throw new Error("Null target setting " + name);
        var isCls = (target instanceof JClass);
        var cls = isCls ? target : target.getClass();
        var f = findField(cls, name);
        f.set(isCls ? null : target, coerceValue(val, f.getType()));
    }

    function cm(target, name) {
        if (!target) throw new Error("Null target calling " + name);
        var args = Array.prototype.slice.call(arguments, 2);
        var isCls = (target instanceof JClass);
        var cls = isCls ? target : target.getClass();
        var methods = findMethods(cls, name);
        var m = pickMethod(methods, args);
        if (!m) throw new Error("Method not found: " + String(cls.getName()) + "." + name + "/" + args.length);
        var ptypes = m.getParameterTypes();
        var jargs = new JObjectArray(args.length);
        for (var i = 0; i < args.length; i++) {
            jargs[i] = coerceValue(args[i], ptypes[i]);
        }
        return m.invoke(isCls ? null : target, jargs);
    }

    function isGdxReady() {
        return Boolean(Gdx.app && Gdx.files && Gdx.gl);
    }

    function ensureGameClasses() {
        if (!CFG) {
            CFG = JClass.forName("age.of.civilizations2.jakowski.lukasz.CFG");
            GameCalendar = JClass.forName("age.of.civilizations2.jakowski.lukasz.Game_Calendar");
            Commands = JClass.forName("age.of.civilizations2.jakowski.lukasz.Commands");
            DiplomacyManager = JClass.forName("age.of.civilizations2.jakowski.lukasz.DiplomacyManager");
            MenuPeaceTreatyResponse = JClass.forName("age.of.civilizations2.jakowski.lukasz.Menu_PeaceTreaty_Response");
            RTS = JClass.forName("age.of.civilizations2.jakowski.lukasz.RTS");
        }
    }

    function runOnGdxThread(fn) {
        if (!isGdxReady()) {
            throw new Error("Game is still initializing LibGDX");
        }
        var latch = new CountDownLatch(1);
        var box = { res: null, err: null };
        Gdx.app.postRunnable(new Runnable({
            run: function () {
                try {
                    ensureGameClasses();
                    box.res = fn();
                } catch (e) {
                    box.err = String(e) + (e && e.stack ? "\n" + e.stack : "");
                } finally {
                    latch.countDown();
                }
            }
        }));
        var ok = latch.await(5, TimeUnit.SECONDS);
        if (!ok) {
            throw new Error("Timed out waiting for LibGDX render thread");
        }
        if (box.err) {
            throw new Error(box.err);
        }
        return box.res;
    }

    function isInCampaign() {
        try {
            var g = gf(CFG, "game");
            var mm = gf(CFG, "menuManager");
            if (!g || !mm) return false;
            return (
                Number(cm(g, "getCivsSize")) > 1 &&
                Number(cm(g, "getProvincesSize")) > 1 &&
                Number(cm(g, "getPlayersSize")) > 0 &&
                (Boolean(cm(mm, "getInGameView")) || !Boolean(cm(mm, "getInMainMenu")))
            );
        } catch (e) {
            return false;
        }
    }

    function getPlayerCivId() {
        var g = gf(CFG, "game");
        if (!g || Number(cm(g, "getPlayersSize")) <= 0) return -1;
        var playerIdx = Number(gf(CFG, "PLAYER_TURNID"));
        var playersSize = Number(cm(g, "getPlayersSize"));
        if (isNaN(playerIdx) || playerIdx < 0 || playerIdx >= playersSize) playerIdx = 0;
        var player0 = cm(g, "getPlayer", playerIdx);
        return player0 ? Number(cm(player0, "getCivID")) : -1;
    }

    function autoRejectPeaceTick() {
        if (!autoRejectPeace || !isInCampaign()) {
            wasRtsRunning = false;
            return 0;
        }
        var g = gf(CFG, "game");
        var mm = gf(CFG, "menuManager");
        if (!g || !mm) return 0;

        var pCivId = getPlayerCivId();
        if (pCivId < 1 || pCivId >= Number(cm(g, "getCivsSize"))) return 0;

        var rtsPaused = RTS ? Boolean(gf(RTS, "PAUSE")) : true;
        var declinedCount = 0;
        var pausedByPeace = false;
        var lastSender = "";

        var playerCiv = cm(g, "getCiv", pCivId);
        if (playerCiv) {
            var diploData = cm(playerCiv, "getCivilization_Diplomacy_GameData");
            var msgBox = diploData ? gf(diploData, "messageBox") : null;
            if (msgBox) {
                var mSize = Number(cm(msgBox, "getMessagesSize"));
                for (var i = mSize - 1; i >= 0; i--) {
                    var msg = cm(msgBox, "getMessage", i);
                    if (!msg) continue;
                    var mt = gf(msg, "messageType");
                    if (!mt || String(cm(mt, "name")) !== "PEACE_TREATY_LIST_OF_DEMANDS") continue;

                    var msgWillPause = Boolean(gf(msg, "willPauseTheGame"));
                    if (!msgWillPause) {
                        pausedByPeace = true;
                    }

                    var tagRaw = gf(msg, "TAG");
                    var tag = tagRaw ? String(tagRaw) : "";
                    var fromCivId = Number(gf(msg, "iFromCivID"));
                    if (fromCivId > 0 && fromCivId < Number(cm(g, "getCivsSize"))) {
                        var fromCiv = cm(g, "getCiv", fromCivId);
                        if (fromCiv) lastSender = String(cm(fromCiv, "getCivName"));
                    }

                    if (tag && Number(cm(g, "getPeaceTreaty_GameDataID", tag)) >= 0) {
                        cm(msg, "onDecline", pCivId);
                    }
                    cm(msgBox, "removeMessage", i);
                    declinedCount++;
                    peaceOffersRejected++;
                    if (lastSender) lastRejectedPeaceFrom = lastSender;
                }
                if (declinedCount > 0) {
                    cm(mm, "rebuildInGame_Messages");
                }
            }
        }

        // If the peace treaty response menu or confirmation dialog is already open, auto-decline & close it.
        if (Boolean(cm(mm, "getInGame_PeaceTreaty_Response"))) {
            var respTagRaw = gf(g, "sRespondToPeaceTreatyID");
            var respTag = respTagRaw ? String(respTagRaw) : "";
            if (respTag && Number(cm(g, "getPeaceTreaty_GameDataID", respTag)) >= 0) {
                cm(DiplomacyManager, "declinePeaceTreaty", pCivId, respTag);
                declinedCount++;
                peaceOffersRejected++;
                if (!lastSender) lastSender = "peace offer";
            }
            sf(g, "sRespondToPeaceTreatyID", "");

            var dt = gf(CFG, "dialogType");
            if (dt) {
                var dName = String(cm(dt, "name"));
                if (dName === "PEACE_TREARY_ACCEPT" || dName === "PEACE_TREARY_REFUSE") {
                    var dlgMenu = cm(mm, "getDialogMenu");
                    if (dlgMenu && Boolean(cm(dlgMenu, "getVisible"))) {
                        cm(dlgMenu, "setVisible", false);
                    }
                }
            }

            cm(MenuPeaceTreatyResponse, "backToInGame");
            cm(mm, "setVisible_Menu_InGame_CurrentWars", false);
        }

        if (declinedCount > 0) {
            if (RTS && wasRtsRunning && rtsPaused && pausedByPeace && Boolean(gf(RTS, "PAUSE"))) {
                cm(RTS, "pauseUnpause");
            }
            var toastObj = gf(CFG, "toast");
            if (toastObj) {
                var toastText = (declinedCount === 1 && lastSender)
                    ? ("[Mod] Auto-declined peace from " + lastSender)
                    : ("[Mod] Auto-declined " + declinedCount + " peace offer(s)");
                cm(toastObj, "setInView", toastText);
            }
        }

        wasRtsRunning = RTS ? !Boolean(gf(RTS, "PAUSE")) : false;
        return declinedCount;
    }

    function summarizeProvince(pid) {
        var g = gf(CFG, "game");
        if (pid < 0 || pid >= Number(cm(g, "getProvincesSize"))) return null;
        var p = cm(g, "getProvince", pid);
        if (!p) return null;
        var ownerId = Number(cm(p, "getCivID"));
        var ownerCiv = (ownerId >= 0 && ownerId < Number(cm(g, "getCivsSize"))) ? cm(g, "getCiv", ownerId) : null;
        var ownerName = ownerCiv ? String(cm(ownerCiv, "getCivName")) : "Neutral";
        var popData = cm(p, "getPopulationData");
        var pop = popData ? Number(cm(popData, "getPopulation")) : 0;
        var army = (ownerId > 0) ? Number(cm(p, "getArmyCivID", ownerId)) : Number(cm(p, "getArmy", 0));
        var coreObj = cm(p, "getCore");
        var hasOwnerCore = (ownerId > 0 && coreObj) ? Boolean(cm(coreObj, "getHaveACore", ownerId)) : false;
        return {
            provinceId: pid,
            name: String(cm(p, "getName") || ("Province #" + pid)),
            ownerCivId: ownerId,
            ownerName: ownerName,
            sea: Boolean(cm(p, "getSeaProvince")),
            wasteland: Number(cm(p, "getWasteland")),
            isCapital: Boolean(cm(p, "getIsCapital")),
            hasOwnerCore: hasOwnerCore,
            population: pop,
            economy: Number(cm(p, "getEconomy")),
            army: army,
            development: Number(Number(cm(p, "getDevelopmentLevel")).toFixed(3)),
            happiness: Number(Number(cm(p, "getHappiness")).toFixed(3)),
            revolutionaryRisk: Number(Number(cm(p, "getRevolutionaryRisk")).toFixed(3)),
            stability: Number(Number(cm(p, "getProvinceStability")).toFixed(3)),
            buildings: {
                farm: Number(cm(p, "getLevelOfFarm")),
                workshop: Number(cm(p, "getLevelOfWorkshop")),
                library: Number(cm(p, "getLevelOfLibrary")),
                armoury: Number(cm(p, "getLevelOfArmoury")),
                fort: Number(cm(p, "getLevelOfFort")),
                port: Number(cm(p, "getLevelOfPort")),
                watchTower: Number(cm(p, "getLevelOfWatchTower")),
                supply: Number(cm(p, "getLevelOfSupply"))
            }
        };
    }

    function summarizeCiv(cid, includeProvinces) {
        var g = gf(CFG, "game");
        if (cid < 0 || cid >= Number(cm(g, "getCivsSize"))) return null;
        var c = cm(g, "getCiv", cid);
        if (!c) return null;
        var numProv = Number(cm(c, "getNumOfProvinces"));
        var totalPop = 0;
        var totalEcon = 0;
        var totalArmy = 0;
        var provList = [];
        for (var i = 0; i < numProv; i++) {
            var pid = Number(cm(c, "getProvinceID", i));
            var p = cm(g, "getProvince", pid);
            if (!p) continue;
            var popData = cm(p, "getPopulationData");
            var pop = popData ? Number(cm(popData, "getPopulation")) : 0;
            var econ = Number(cm(p, "getEconomy"));
            var army = Number(cm(p, "getArmyCivID", cid));
            totalPop += pop;
            totalEcon += econ;
            totalArmy += army;
            if (includeProvinces) {
                provList.push({
                    provinceId: pid,
                    name: String(cm(p, "getName") || ("Province #" + pid)),
                    population: pop,
                    economy: econ,
                    army: army,
                    happiness: Number(Number(cm(p, "getHappiness")).toFixed(3)),
                    development: Number(Number(cm(p, "getDevelopmentLevel")).toFixed(3))
                });
            }
        }
        var im = gf(CFG, "ideologiesManager");
        var ideoId = Number(cm(c, "getIdeologyID"));
        var ideoName = "";
        if (im && ideoId >= 0 && ideoId < Number(cm(im, "getIdeologiesSize"))) {
            ideoName = String(cm(cm(im, "getIdeology", ideoId), "getName"));
        }
        var allianceId = Number(cm(c, "getAllianceID"));
        var allianceName = "";
        if (allianceId > 0 && allianceId < Number(cm(g, "getAlliancesSize"))) {
            var alObj = cm(g, "getAlliance", allianceId);
            if (alObj) allianceName = String(cm(alObj, "getAllianceName"));
        }
        var out = {
            civId: cid,
            name: String(cm(c, "getCivName")),
            tag: String(cm(c, "getCivTag")),
            ideologyId: ideoId,
            ideologyName: ideoName,
            allianceId: allianceId,
            allianceName: allianceName,
            money: Number(cm(c, "getMoney")),
            movePoints: Number(cm(c, "getMovePoints")),
            diplomacyPoints: Number(cm(c, "getDiplomacyPoints")),
            techLevel: Number(Number(cm(c, "getTechnologyLevel")).toFixed(3)),
            taxationLevel: Number(Number(cm(c, "getTaxationLevel")).toFixed(3)),
            warWeariness: Number(Number(cm(c, "getWarWeariness")).toFixed(3)),
            loansCount: Number(cm(c, "getLoansSize")),
            goldenAges: {
                science: Number(cm(c, "getGoldenAge_Science")),
                military: Number(cm(c, "getGoldenAge_Military")),
                prosperity: Number(cm(c, "getGoldenAge_Prosperity"))
            },
            spendings: {
                research: Number(Number(cm(c, "getSpendings_Research")).toFixed(3)),
                investments: Number(Number(cm(c, "getSpendings_Investments")).toFixed(3)),
                goods: Number(Number(cm(c, "getSpendings_Goods")).toFixed(3))
            },
            numProvinces: numProv,
            capitalProvinceId: Number(cm(c, "getCapitalProvinceID")),
            puppetOfCivId: Number(cm(c, "getPuppetOfCivID")),
            isAtWar: Boolean(cm(c, "isAtWar")),
            totalPopulation: totalPop,
            totalEconomy: totalEcon,
            totalArmy: totalArmy
        };
        if (includeProvinces) {
            out.provinces = provList;
        }
        return out;
    }

    function getStatusSnapshot() {
        return runOnGdxThread(function () {
            var inCampaign = isInCampaign();
            var mm = gf(CFG, "menuManager");
            var g = gf(CFG, "game");
            if (!inCampaign) {
                return {
                    connected: true,
                    bridgeVersion: BRIDGE_VERSION,
                    inCampaign: false,
                    inMainMenu: mm ? Boolean(cm(mm, "getInMainMenu")) : true,
                    inGameView: mm ? Boolean(cm(mm, "getInGameView")) : false,
                    playersSize: g ? Number(cm(g, "getPlayersSize")) : 0,
                    sandboxMode: Boolean(gf(CFG, "SANDBOX_MODE")),
                    fogOfWar: Number(gf(CFG, "FOG_OF_WAR")),
                    rtsPaused: RTS ? Boolean(gf(RTS, "PAUSE")) : true,
                    rtsSpeed: RTS ? Number(gf(RTS, "SPEED")) : 1,
                    rtsMaxSpeed: RTS ? Number(gf(RTS, "MAX_SPEED")) : 5,
                    autoRejectPeace: autoRejectPeace,
                    peaceOffersRejected: peaceOffersRejected,
                    lastRejectedPeaceFrom: lastRejectedPeaceFrom
                };
            }
            var pCivId = getPlayerCivId();
            var activePid = Number(cm(g, "getActiveProvinceID"));
            var wars = [];
            var warsSize = Number(cm(g, "getWarsSize"));
            for (var w = 0; w < warsSize; w++) {
                var wg = cm(g, "getWar", w);
                if (!wg) continue;
                var aggr = [];
                var defs = [];
                var aggrSize = Number(cm(wg, "getAggressorsSize"));
                for (var a = 0; a < aggrSize; a++) {
                    var ac = Number(cm(cm(wg, "getAggressorID", a), "getCivID"));
                    aggr.push({ civId: ac, name: String(cm(cm(g, "getCiv", ac), "getCivName")) });
                }
                var defsSize = Number(cm(wg, "getDefendersSize"));
                for (var d = 0; d < defsSize; d++) {
                    var dc = Number(cm(cm(wg, "getDefenderID", d), "getCivID"));
                    defs.push({ civId: dc, name: String(cm(cm(g, "getCiv", dc), "getCivName")) });
                }
                wars.push({ warIndex: w, startTurn: Number(cm(wg, "getWarTurnID")), aggressors: aggr, defenders: defs });
            }

            var topCivs = [];
            var civsSize = Number(cm(g, "getCivsSize"));
            for (var ci = 1; ci < civsSize; ci++) {
                var cv = cm(g, "getCiv", ci);
                if (!cv) continue;
                var np = Number(cm(cv, "getNumOfProvinces"));
                if (np > 0) {
                    topCivs.push({
                        civId: ci,
                        name: String(cm(cv, "getCivName")),
                        tag: String(cm(cv, "getCivTag")),
                        numProvinces: np,
                        money: Number(cm(cv, "getMoney")),
                        techLevel: Number(Number(cm(cv, "getTechnologyLevel")).toFixed(2)),
                        relationToPlayer: (pCivId > 0 && ci !== pCivId) ? Number(Number(cm(g, "getCivRelation_OfCivB", pCivId, ci)).toFixed(1)) : 0,
                        atWarWithPlayer: (pCivId > 0 && ci !== pCivId) ? Boolean(cm(g, "getCivsAtWar", pCivId, ci)) : false
                    });
                }
            }
            topCivs.sort(function (x, y) { return y.numProvinces - x.numProvinces; });

            return {
                connected: true,
                bridgeVersion: BRIDGE_VERSION,
                inCampaign: true,
                turn: Number(gf(GameCalendar, "TURN_ID")),
                date: String(cm(GameCalendar, "getCurrentDate")),
                gameSpeed: Number(Number(gf(GameCalendar, "GAME_SPEED")).toFixed(2)),
                aiAggressiveness: Number(Number(gf(GameCalendar, "AI_AGGRESSIVNESS")).toFixed(2)),
                sandboxMode: Boolean(gf(CFG, "SANDBOX_MODE")),
                fogOfWar: Number(gf(CFG, "FOG_OF_WAR")),
                spectatorMode: Boolean(gf(CFG, "SPECTATOR_MODE")),
                rtsPaused: RTS ? Boolean(gf(RTS, "PAUSE")) : true,
                rtsSpeed: RTS ? Number(gf(RTS, "SPEED")) : 1,
                rtsMaxSpeed: RTS ? Number(gf(RTS, "MAX_SPEED")) : 5,
                autoRejectPeace: autoRejectPeace,
                peaceOffersRejected: peaceOffersRejected,
                lastRejectedPeaceFrom: lastRejectedPeaceFrom,
                player: pCivId > 0 ? summarizeCiv(pCivId, false) : null,
                activeProvince: activePid >= 0 ? summarizeProvince(activePid) : null,
                wars: wars,
                topCivs: topCivs.slice(0, 25),
                totalActiveCivs: topCivs.length,
                totalProvinces: Number(cm(g, "getProvincesSize"))
            };
        });
    }

    function handleInspect(query) {
        return runOnGdxThread(function () {
            if (!isInCampaign()) {
                return { ok: false, error: "Not currently in a loaded campaign" };
            }
            var g = gf(CFG, "game");
            var typ = String(query.type || "civs");
            var q = String(query.q || "").toLowerCase();
            var id = query.id !== undefined ? Number(query.id) : -1;
            var limit = query.limit !== undefined ? Math.min(100, Math.max(1, Number(query.limit))) : 30;
            var civsSize = Number(cm(g, "getCivsSize"));
            var provsSize = Number(cm(g, "getProvincesSize"));

            if (typ === "civ") {
                if (id < 0 && q) {
                    for (var i = 1; i < civsSize; i++) {
                        var cv = cm(g, "getCiv", i);
                        if (cv && (String(cm(cv, "getCivName")).toLowerCase().indexOf(q) >= 0 || String(cm(cv, "getCivTag")).toLowerCase() === q)) {
                            id = i;
                            break;
                        }
                    }
                }
                var cdata = summarizeCiv(id, true);
                return cdata ? { ok: true, civ: cdata } : { ok: false, error: "Civilization not found" };
            }

            if (typ === "province") {
                if (id < 0 && q) {
                    for (var p = 0; p < provsSize; p++) {
                        var pr = cm(g, "getProvince", p);
                        if (pr && String(cm(pr, "getName") || "").toLowerCase().indexOf(q) >= 0) {
                            id = p;
                            break;
                        }
                    }
                }
                var pdata = summarizeProvince(id);
                return pdata ? { ok: true, province: pdata } : { ok: false, error: "Province not found" };
            }

            if (typ === "provinces") {
                var results = [];
                var filterCiv = query.civId !== undefined ? Number(query.civId) : -1;
                for (var pi = 0; pi < provsSize; pi++) {
                    var prov = cm(g, "getProvince", pi);
                    if (!prov || Boolean(cm(prov, "getSeaProvince"))) continue;
                    if (filterCiv >= 0 && Number(cm(prov, "getCivID")) !== filterCiv) continue;
                    var pname = String(cm(prov, "getName") || "");
                    if (q && pname.toLowerCase().indexOf(q) < 0) continue;
                    results.push(summarizeProvince(pi));
                    if (results.length >= limit) break;
                }
                return { ok: true, provinces: results };
            }

            if (typ === "civs") {
                var cres = [];
                var pCiv = getPlayerCivId();
                for (var ci = 1; ci < civsSize; ci++) {
                    var civ = cm(g, "getCiv", ci);
                    if (!civ) continue;
                    var cname = String(cm(civ, "getCivName"));
                    var ctag = String(cm(civ, "getCivTag"));
                    if (q && cname.toLowerCase().indexOf(q) < 0 && ctag.toLowerCase().indexOf(q) < 0) continue;
                    var np = Number(cm(civ, "getNumOfProvinces"));
                    if (!q && np <= 0) continue;
                    cres.push({
                        civId: ci,
                        name: cname,
                        tag: ctag,
                        numProvinces: np,
                        money: Number(cm(civ, "getMoney")),
                        techLevel: Number(Number(cm(civ, "getTechnologyLevel")).toFixed(2)),
                        atWar: Boolean(cm(civ, "isAtWar")),
                        relationToPlayer: (pCiv > 0 && ci !== pCiv) ? Number(Number(cm(g, "getCivRelation_OfCivB", pCiv, ci)).toFixed(1)) : 0
                    });
                    if (cres.length >= limit) break;
                }
                return { ok: true, civs: cres };
            }

            if (typ === "ideologies") {
                var im = gf(CFG, "ideologiesManager");
                var ires = [];
                if (im) {
                    var iCount = Number(cm(im, "getIdeologiesSize"));
                    for (var ii = 0; ii < iCount; ii++) {
                        var ideo = cm(im, "getIdeology", ii);
                        if (!ideo) continue;
                        ires.push({
                            ideologyId: ii,
                            name: String(cm(ideo, "getName")),
                            extraTag: String(cm(ideo, "getExtraTag"))
                        });
                    }
                }
                return { ok: true, ideologies: ires };
            }

            if (typ === "alliances") {
                var ares = [];
                var alSize = Number(cm(g, "getAlliancesSize"));
                for (var ai = 1; ai < alSize; ai++) {
                    var al = cm(g, "getAlliance", ai);
                    if (!al) continue;
                    var mems = [];
                    var mCount = Number(cm(al, "getCivilizationsSize"));
                    for (var mi = 0; mi < mCount; mi++) {
                        var mcid = Number(cm(al, "getCivilization", mi));
                        var mciv = cm(g, "getCiv", mcid);
                        mems.push({ civId: mcid, name: mciv ? String(cm(mciv, "getCivName")) : ("Civ #" + mcid) });
                    }
                    ares.push({
                        allianceId: ai,
                        name: String(cm(al, "getAllianceName")),
                        members: mems,
                        provinces: Number(cm(al, "countProvinces")),
                        population: Number(cm(al, "countPopulation")),
                        economy: Number(cm(al, "countEconomy"))
                    });
                }
                return { ok: true, alliances: ares };
            }

            return { ok: false, error: "Unknown inspect type: " + typ };
        });
    }

    function resolveCivId(raw) {
        var g = gf(CFG, "game");
        if (raw === undefined || raw === null || raw === "player") {
            return getPlayerCivId();
        }
        if (typeof raw === "number" || /^\d+$/.test(String(raw))) {
            return Number(raw);
        }
        var needle = String(raw).toLowerCase().trim();
        var exact = -1;
        var partial = -1;
        var civsSize = Number(cm(g, "getCivsSize"));
        for (var i = 1; i < civsSize; i++) {
            var c = cm(g, "getCiv", i);
            if (!c) continue;
            var nm = String(cm(c, "getCivName")).toLowerCase();
            var tg = String(cm(c, "getCivTag")).toLowerCase();
            var np = Number(cm(c, "getNumOfProvinces"));
            if (nm === needle || tg === needle) {
                if (np > 0) return i;
                if (exact < 0) exact = i;
            } else if (nm.indexOf(needle) >= 0 && partial < 0 && np > 0) {
                partial = i;
            }
        }
        return exact >= 0 ? exact : partial;
    }

    function resolveProvinceId(raw) {
        var g = gf(CFG, "game");
        if (raw === undefined || raw === null || raw === "active" || raw === "selected") {
            return Number(cm(g, "getActiveProvinceID"));
        }
        if (typeof raw === "number" || /^\d+$/.test(String(raw))) {
            return Number(raw);
        }
        var needle = String(raw).toLowerCase().trim();
        var provsSize = Number(cm(g, "getProvincesSize"));
        for (var i = 0; i < provsSize; i++) {
            var p = cm(g, "getProvince", i);
            if (!p || Boolean(cm(p, "getSeaProvince"))) continue;
            if (String(cm(p, "getName") || "").toLowerCase() === needle) return i;
        }
        for (var j = 0; j < provsSize; j++) {
            var p2 = cm(g, "getProvince", j);
            if (!p2 || Boolean(cm(p2, "getSeaProvince"))) continue;
            if (String(cm(p2, "getName") || "").toLowerCase().indexOf(needle) >= 0) return j;
        }
        return -1;
    }

    function applyProvinceExtras(prov, act, coreCivId) {
        if (act.farm !== undefined) cm(prov, "setLevelOfFarm", Math.max(0, Math.round(Number(act.farm))));
        if (act.workshop !== undefined) cm(prov, "setLevelOfWorkshop", Math.max(0, Math.round(Number(act.workshop))));
        if (act.library !== undefined) cm(prov, "setLevelOfLibrary", Math.max(0, Math.round(Number(act.library))));
        if (act.armoury !== undefined) cm(prov, "setLevelOfArmoury", Math.max(0, Math.round(Number(act.armoury))));
        if (act.fort !== undefined) cm(prov, "setLevelOfFort", Math.max(0, Math.round(Number(act.fort))));
        if (act.port !== undefined) cm(prov, "setLevelOfPort", Math.max(0, Math.round(Number(act.port))));
        if (act.watchTower !== undefined) cm(prov, "setLevelOfWatchTower", Math.max(0, Math.round(Number(act.watchTower))));
        if (act.supply !== undefined) cm(prov, "setLevelOfSupply", Math.max(0, Math.round(Number(act.supply))));
        if (act.addCore) {
            var targetCoreCiv = act.coreCivId !== undefined ? resolveCivId(act.coreCivId) : coreCivId;
            var coreObj = cm(prov, "getCore");
            if (coreObj && targetCoreCiv > 0 && !Boolean(cm(coreObj, "getHaveACore", targetCoreCiv))) {
                cm(coreObj, "addNewCore", targetCoreCiv, Number(gf(GameCalendar, "TURN_ID")));
            }
        }
    }

    function resolveIdeologyExtraTag(raw) {
        var im = gf(CFG, "ideologiesManager");
        if (!im) return null;
        var count = Number(cm(im, "getIdeologiesSize"));
        if (typeof raw === "number" || /^\d+$/.test(String(raw))) {
            var idx = Number(raw);
            if (idx >= 0 && idx < count) {
                return String(cm(cm(im, "getIdeology", idx), "getExtraTag"));
            }
            return null;
        }
        var needle = String(raw).toLowerCase().trim();
        for (var i = 0; i < count; i++) {
            var ideo = cm(im, "getIdeology", i);
            if (!ideo) continue;
            var nm = String(cm(ideo, "getName")).toLowerCase();
            var tg = String(cm(ideo, "getExtraTag")).toLowerCase();
            if (nm === needle || tg === needle) return String(cm(ideo, "getExtraTag"));
        }
        for (var j = 0; j < count; j++) {
            var ideo2 = cm(im, "getIdeology", j);
            if (!ideo2) continue;
            if (String(cm(ideo2, "getName")).toLowerCase().indexOf(needle) >= 0) {
                return String(cm(ideo2, "getExtraTag"));
            }
        }
        return null;
    }

    function applySingleAction(act) {
        var g = gf(CFG, "game");
        var mm = gf(CFG, "menuManager");
        var t = String(act.type || "");
        var pCivId = getPlayerCivId();

        if (t === "set_auto_reject_peace") {
            autoRejectPeace = Boolean(act.enabled);
            var declinedNow = 0;
            if (autoRejectPeace && isInCampaign()) {
                declinedNow = autoRejectPeaceTick();
            }
            return {
                ok: true,
                type: t,
                autoRejectPeace: autoRejectPeace,
                declinedNow: declinedNow,
                peaceOffersRejected: peaceOffersRejected
            };
        }

        if (t === "set_game_rules") {
            if (act.sandboxMode !== undefined) sf(CFG, "SANDBOX_MODE", Boolean(act.sandboxMode));
            if (act.fogOfWar !== undefined) sf(CFG, "FOG_OF_WAR", Number(act.fogOfWar));
            if (act.spectatorMode !== undefined) sf(CFG, "SPECTATOR_MODE", Boolean(act.spectatorMode));
            if (act.gameSpeed !== undefined) sf(GameCalendar, "GAME_SPEED", Number(act.gameSpeed));
            if (act.aiAggressiveness !== undefined) sf(GameCalendar, "AI_AGGRESSIVNESS", Number(act.aiAggressiveness));
            if (act.colonization !== undefined) sf(GameCalendar, "ENABLE_COLONIZATION", Boolean(act.colonization));
            if (act.autoRejectPeace !== undefined) {
                autoRejectPeace = Boolean(act.autoRejectPeace);
                if (autoRejectPeace && isInCampaign()) autoRejectPeaceTick();
            }
            return { ok: true, type: t, detail: "Updated game rules", autoRejectPeace: autoRejectPeace };
        }

        if (t === "set_rts_state") {
            if (!RTS) return { ok: false, type: t, error: "RTS controller unavailable" };
            var prevPaused = Boolean(gf(RTS, "PAUSE"));
            var prevSpeed = Number(gf(RTS, "SPEED"));
            if (act.paused !== undefined) {
                var wantPaused = Boolean(act.paused);
                if (wantPaused !== prevPaused) cm(RTS, "pauseUnpause");
            }
            if (act.togglePause) {
                cm(RTS, "pauseUnpause");
            }
            if (act.speed !== undefined) {
                var maxSpd = Number(gf(RTS, "MAX_SPEED")) || 5;
                var nextSpd = Math.max(1, Math.min(maxSpd, Math.round(Number(act.speed))));
                sf(RTS, "SPEED", nextSpd);
            }
            return {
                ok: true,
                type: t,
                beforePaused: prevPaused,
                beforeSpeed: prevSpeed,
                rtsPaused: Boolean(gf(RTS, "PAUSE")),
                rtsSpeed: Number(gf(RTS, "SPEED"))
            };
        }

        if (t === "toast") {
            var toastObj = gf(CFG, "toast");
            if (toastObj && act.message) {
                cm(toastObj, "setInView", String(act.message));
            }
            return { ok: true, type: t };
        }

        if (!isInCampaign()) {
            return { ok: false, type: t, error: "No active campaign loaded" };
        }

        if (t === "set_money" || t === "add_money") {
            var cid = resolveCivId(act.civId !== undefined ? act.civId : act.civ);
            var civ = cm(g, "getCiv", cid);
            if (!civ) return { ok: false, type: t, error: "Civilization not found" };
            var before = Number(cm(civ, "getMoney"));
            var next = (t === "add_money") ? (before + Math.round(Number(act.amount))) : Math.round(Number(act.amount));
            cm(civ, "setMoney", next);
            if (cid === pCivId && mm) cm(mm, "updateInGame_TOP_Money", cid);
            return { ok: true, type: t, civId: cid, before: before, after: Number(cm(civ, "getMoney")) };
        }

        if (t === "set_move_points" || t === "add_move_points") {
            var cid2 = resolveCivId(act.civId !== undefined ? act.civId : act.civ);
            var civ2 = cm(g, "getCiv", cid2);
            if (!civ2) return { ok: false, type: t, error: "Civilization not found" };
            var b2 = Number(cm(civ2, "getMovePoints"));
            var n2 = (t === "add_move_points") ? (b2 + Math.round(Number(act.amount))) : Math.round(Number(act.amount));
            cm(civ2, "setMovePoints", Math.max(0, n2));
            if (cid2 === pCivId && mm) cm(mm, "updateInGame_TOP_MovementPoints", cid2);
            return { ok: true, type: t, civId: cid2, before: b2, after: Number(cm(civ2, "getMovePoints")) };
        }

        if (t === "set_diplomacy_points" || t === "add_diplomacy_points") {
            var cid3 = resolveCivId(act.civId !== undefined ? act.civId : act.civ);
            var civ3 = cm(g, "getCiv", cid3);
            if (!civ3) return { ok: false, type: t, error: "Civilization not found" };
            var b3 = Number(cm(civ3, "getDiplomacyPoints"));
            var n3 = (t === "add_diplomacy_points") ? (b3 + Math.round(Number(act.amount))) : Math.round(Number(act.amount));
            cm(civ3, "setDiplomacyPoints", Math.max(0, n3));
            if (cid3 === pCivId && mm) cm(mm, "updateInGame_TOP_DiplomacyPoints", cid3);
            return { ok: true, type: t, civId: cid3, before: b3, after: Number(cm(civ3, "getDiplomacyPoints")) };
        }

        if (t === "set_technology" || t === "add_technology") {
            var cid4 = resolveCivId(act.civId !== undefined ? act.civId : act.civ);
            var civ4 = cm(g, "getCiv", cid4);
            if (!civ4) return { ok: false, type: t, error: "Civilization not found" };
            var b4 = Number(cm(civ4, "getTechnologyLevel"));
            var n4 = (t === "add_technology") ? (b4 + Number(act.amount)) : Number(act.level !== undefined ? act.level : act.amount);
            cm(civ4, "setTechnologyLevel", Math.max(0.0, n4));
            if (cid4 === pCivId && mm) cm(mm, "updateInGame_TOP_All", cid4);
            return { ok: true, type: t, civId: cid4, before: b4, after: Number(cm(civ4, "getTechnologyLevel")) };
        }

        if (t === "set_civ_stats") {
            var cid5 = resolveCivId(act.civId !== undefined ? act.civId : act.civ);
            var civ5 = cm(g, "getCiv", cid5);
            if (!civ5) return { ok: false, type: t, error: "Civilization not found" };
            if (act.taxationLevel !== undefined) cm(civ5, "setTaxationLevel", Number(act.taxationLevel));
            if (act.warWeariness !== undefined) cm(civ5, "setWarWeariness", Math.max(0.0, Number(act.warWeariness)));
            if (act.research !== undefined) cm(civ5, "setSpendings_Research", Number(act.research));
            if (act.investments !== undefined) cm(civ5, "setSpendings_Investments", Number(act.investments));
            if (act.goods !== undefined) cm(civ5, "setSpendings_Goods", Number(act.goods));
            if (act.capitalProvinceId !== undefined) cm(civ5, "setCapitalProvinceID", Number(act.capitalProvinceId));
            if (act.goldenAgeScience !== undefined) cm(civ5, "setGoldenAge_Science", Math.max(0, Math.round(Number(act.goldenAgeScience))));
            if (act.goldenAgeMilitary !== undefined) cm(civ5, "setGoldenAge_Military", Math.max(0, Math.round(Number(act.goldenAgeMilitary))));
            if (act.goldenAgeProsperity !== undefined) cm(civ5, "setGoldenAge_Prosperity", Math.max(0, Math.round(Number(act.goldenAgeProsperity))));
            if (act.vassalLibertyDesire !== undefined) cm(civ5, "setVassalLiberityDesire", Math.max(0.0, Number(act.vassalLibertyDesire)));
            if (act.clearLoans) cm(civ5, "clearLoans");
            if (act.ideology !== undefined || act.ideologyId !== undefined) {
                var etag = resolveIdeologyExtraTag(act.ideologyId !== undefined ? act.ideologyId : act.ideology);
                if (etag === null) return { ok: false, type: t, error: "Ideology not found" };
                cm(g, "updateCivilizationIdeology", cid5, etag);
            }
            if (cid5 === pCivId && mm) cm(mm, "updateInGame_TOP_All", cid5);
            return { ok: true, type: t, civId: cid5 };
        }

        if (t === "set_ideology") {
            var cidI = resolveCivId(act.civId !== undefined ? act.civId : act.civ);
            var civI = cm(g, "getCiv", cidI);
            if (!civI) return { ok: false, type: t, error: "Civilization not found" };
            var prevIdeo = Number(cm(civI, "getIdeologyID"));
            var etag2 = resolveIdeologyExtraTag(act.ideologyId !== undefined ? act.ideologyId : act.ideology);
            if (etag2 === null) return { ok: false, type: t, error: "Ideology not found" };
            cm(g, "updateCivilizationIdeology", cidI, etag2);
            if (cidI === pCivId && mm) cm(mm, "updateInGame_TOP_All", cidI);
            return { ok: true, type: t, civId: cidI, before: prevIdeo, after: Number(cm(civI, "getIdeologyID")) };
        }

        if (t === "set_province") {
            var pid = resolveProvinceId(act.provinceId !== undefined ? act.provinceId : act.province);
            var p = (pid >= 0 && pid < Number(cm(g, "getProvincesSize"))) ? cm(g, "getProvince", pid) : null;
            if (!p) return { ok: false, type: t, error: "Province not found (select one on the map or specify provinceId/name)" };
            var prev = summarizeProvince(pid);
            if (act.ownerCivId !== undefined || act.owner !== undefined) {
                var newOwner = resolveCivId(act.ownerCivId !== undefined ? act.ownerCivId : act.owner);
                if (newOwner >= 0) {
                    cm(p, "setCivID", newOwner, false);
                }
            }
            var curOwner = Number(cm(p, "getCivID"));
            var popData = cm(p, "getPopulationData");
            if (act.population !== undefined && popData) {
                var popVal = Math.max(100, Math.round(Number(act.population)));
                var popTargetCiv = curOwner > 0 ? curOwner : 0;
                cm(popData, "setPopulationOfCivID", popTargetCiv, popVal);
                cm(popData, "updatePopulationOfProvince");
            }
            if (act.economy !== undefined) cm(p, "setEconomy", Math.max(0, Math.round(Number(act.economy))));
            if (act.development !== undefined) cm(p, "setDevelopmentLevel", Math.max(0.0, Number(act.development)));
            if (act.happiness !== undefined) {
                var h = Number(act.happiness);
                if (h > 1.0) h = h / 100.0;
                cm(p, "setHappiness", Math.max(0.0, Math.min(1.0, h)));
            }
            if (act.revolutionaryRisk !== undefined) {
                var rr = Number(act.revolutionaryRisk);
                if (rr > 1.0) rr = rr / 100.0;
                cm(p, "setRevolutionaryRisk", Math.max(0.0, Math.min(1.0, rr)));
            }
            if (act.army !== undefined) {
                cm(p, "updateArmy", curOwner, Math.max(0, Math.round(Number(act.army))));
            } else if (act.armyDelta !== undefined) {
                var curA = Number(cm(p, "getArmyCivID", curOwner));
                cm(p, "updateArmy", curOwner, Math.max(0, curA + Math.round(Number(act.armyDelta))));
            }
            applyProvinceExtras(p, act, curOwner);
            cm(p, "updateArmyWidth_ALL");
            cm(p, "updateProvinceStability");
            if (mm) cm(mm, "updateInGame_ProvinceInfoGraph", pid);
            if (pCivId > 0 && mm) cm(mm, "updateInGame_TOP_All", pCivId);
            return { ok: true, type: t, provinceId: pid, before: prev, after: summarizeProvince(pid) };
        }

        if (t === "bulk_civ_provinces") {
            var cidB = resolveCivId(act.civId !== undefined ? act.civId : act.civ);
            var civB = cm(g, "getCiv", cidB);
            if (!civB) return { ok: false, type: t, error: "Civilization not found" };
            var count = Number(cm(civB, "getNumOfProvinces"));
            var updated = 0;
            var captureUndo = count <= 150;
            var beforeProvinces = captureUndo ? [] : null;
            for (var idx = 0; idx < count; idx++) {
                var pidB = Number(cm(civB, "getProvinceID", idx));
                var prB = cm(g, "getProvince", pidB);
                if (!prB) continue;
                if (beforeProvinces) beforeProvinces.push(summarizeProvince(pidB));
                if (act.happiness !== undefined) {
                    var hb = Number(act.happiness);
                    if (hb > 1.0) hb = hb / 100.0;
                    cm(prB, "setHappiness", Math.max(0.0, Math.min(1.0, hb)));
                }
                if (act.revolutionaryRisk !== undefined) {
                    var rrb = Number(act.revolutionaryRisk);
                    if (rrb > 1.0) rrb = rrb / 100.0;
                    cm(prB, "setRevolutionaryRisk", Math.max(0.0, Math.min(1.0, rrb)));
                }
                if (act.development !== undefined) cm(prB, "setDevelopmentLevel", Math.max(0.0, Number(act.development)));
                if (act.developmentMin !== undefined && Number(cm(prB, "getDevelopmentLevel")) < Number(act.developmentMin)) {
                    cm(prB, "setDevelopmentLevel", Number(act.developmentMin));
                }
                if (act.economy !== undefined) cm(prB, "setEconomy", Math.max(0, Math.round(Number(act.economy))));
                if (act.economyAdd !== undefined) cm(prB, "setEconomy", Math.max(0, Number(cm(prB, "getEconomy")) + Math.round(Number(act.economyAdd))));
                if (act.economyMul !== undefined) cm(prB, "setEconomy", Math.max(0, Math.round(Number(cm(prB, "getEconomy")) * Number(act.economyMul))));
                var popB = cm(prB, "getPopulationData");
                if (act.population !== undefined && popB) {
                    cm(popB, "setPopulationOfCivID", cidB, Math.max(100, Math.round(Number(act.population))));
                    cm(popB, "updatePopulationOfProvince");
                }
                if (act.populationMul !== undefined && popB) {
                    var curPop = Number(cm(popB, "getPopulationOfCivID", cidB));
                    if (curPop > 0) {
                        cm(popB, "setPopulationOfCivID", cidB, Math.max(100, Math.round(curPop * Number(act.populationMul))));
                        cm(popB, "updatePopulationOfProvince");
                    }
                }
                if (act.army !== undefined) cm(prB, "updateArmy", cidB, Math.max(0, Math.round(Number(act.army))));
                if (act.armyAdd !== undefined) cm(prB, "updateArmy", cidB, Math.max(0, Number(cm(prB, "getArmyCivID", cidB)) + Math.round(Number(act.armyAdd))));
                applyProvinceExtras(prB, act, cidB);
                cm(prB, "updateArmyWidth_ALL");
                cm(prB, "updateProvinceStability");
                updated++;
            }
            if (cidB === pCivId && mm) cm(mm, "updateInGame_TOP_All", cidB);
            var bulkOut = { ok: true, type: t, civId: cidB, provincesUpdated: updated };
            if (beforeProvinces) bulkOut.beforeProvinces = beforeProvinces;
            return bulkOut;
        }

        if (t === "diplomacy") {
            var op = String(act.op || "");
            var cA = resolveCivId(act.civA !== undefined ? act.civA : "player");
            if (cA < 1) return { ok: false, type: t, error: "Invalid civA" };
            if (op === "white_peace_all") {
                var ws = Number(cm(g, "getWarsSize"));
                var enemies = [];
                for (var wi = 0; wi < ws; wi++) {
                    var wg = cm(g, "getWar", wi);
                    if (!wg) continue;
                    var inAggr = false;
                    var inDef = false;
                    var aSz = Number(cm(wg, "getAggressorsSize"));
                    var dSz = Number(cm(wg, "getDefendersSize"));
                    for (var ai = 0; ai < aSz; ai++) {
                        if (Number(cm(cm(wg, "getAggressorID", ai), "getCivID")) === cA) inAggr = true;
                    }
                    for (var di = 0; di < dSz; di++) {
                        if (Number(cm(cm(wg, "getDefenderID", di), "getCivID")) === cA) inDef = true;
                    }
                    if (inAggr) {
                        for (var di2 = 0; di2 < dSz; di2++) enemies.push(Number(cm(cm(wg, "getDefenderID", di2), "getCivID")));
                    } else if (inDef) {
                        for (var ai2 = 0; ai2 < aSz; ai2++) enemies.push(Number(cm(cm(wg, "getAggressorID", ai2), "getCivID")));
                    }
                }
                for (var ei = 0; ei < enemies.length; ei++) {
                    cm(g, "whitePeace", cA, enemies[ei]);
                }
                if (pCivId > 0 && mm) cm(mm, "updateInGame_TOP_All", pCivId);
                return { ok: true, type: t, op: op, civA: cA, peacedCount: enemies.length };
            }
            var cB = resolveCivId(act.civB);
            if (cB < 1) return { ok: false, type: t, error: "Invalid civB" };
            var dipMeta = { ok: true, type: t, op: op, civA: cA, civB: cB };
            if (op === "declare_war") {
                cm(g, "declareWar", cA, cB, false);
            } else if (op === "white_peace") {
                cm(g, "whitePeace", cA, cB);
            } else if (op === "white_peace_return") {
                cm(g, "whitePeace_ReturnProvincesToRightfulOwners", cA, cB);
            } else if (op === "set_relation") {
                dipMeta.beforeRelationAB = Number(cm(g, "getCivRelation_OfCivB", cA, cB));
                dipMeta.beforeRelationBA = Number(cm(g, "getCivRelation_OfCivB", cB, cA));
                var val = Number(act.value !== undefined ? act.value : 100);
                cm(g, "setCivRelation_OfCivB", cA, cB, val);
                cm(g, "setCivRelation_OfCivB", cB, cA, val);
            } else if (op === "set_truce") {
                cm(g, "setCivTruce", cA, cB, Math.max(0, Math.round(Number(act.value !== undefined ? act.value : 20))));
            } else if (op === "set_non_aggression") {
                cm(g, "setCivNonAggressionPact", cA, cB, Math.max(0, Math.round(Number(act.value !== undefined ? act.value : 20))));
            } else if (op === "set_defensive_pact") {
                cm(g, "setDefensivePact", cA, cB, Math.max(0, Math.round(Number(act.value !== undefined ? act.value : 20))));
            } else if (op === "set_military_access") {
                cm(g, "setMilitaryAccess", cA, cB, Math.max(0, Math.round(Number(act.value !== undefined ? act.value : 20))));
            } else if (op === "set_vassal") {
                var vassalCiv = cm(g, "getCiv", cB);
                dipMeta.beforePuppetOf = vassalCiv ? Number(cm(vassalCiv, "getPuppetOfCivID")) : cB;
                cm(g, "setVassal_OfCiv", cB, cA);
            } else if (op === "free_vassal") {
                var freedCiv = cm(g, "getCiv", cB);
                dipMeta.beforePuppetOf = freedCiv ? Number(cm(freedCiv, "getPuppetOfCivID")) : cB;
                cm(g, "ressetVassal_CivID", cB);
            } else if (op === "annex_civ") {
                var victim = cm(g, "getCiv", cB);
                var pids = [];
                var vCount = Number(cm(victim, "getNumOfProvinces"));
                for (var vi = 0; vi < vCount; vi++) {
                    pids.push(Number(cm(victim, "getProvinceID", vi)));
                }
                for (var vj = 0; vj < pids.length; vj++) {
                    cm(cm(g, "getProvince", pids[vj]), "setCivID", cA, false);
                }
                dipMeta.annexedProvinceIds = pids;
            } else {
                return { ok: false, type: t, error: "Unknown diplomacy op: " + op };
            }
            if (pCivId > 0 && mm) cm(mm, "updateInGame_TOP_All", pCivId);
            return dipMeta;
        }

        if (t === "select_province") {
            var spid = resolveProvinceId(act.provinceId !== undefined ? act.provinceId : act.province);
            if (spid < 0) return { ok: false, type: t, error: "Province not found" };
            cm(g, "setActiveProvinceID", spid);
            return { ok: true, type: t, provinceId: spid };
        }

        if (t === "command") {
            cm(Commands, "execute", String(act.cmd || ""));
            return { ok: true, type: t, cmd: String(act.cmd || "") };
        }

        return { ok: false, type: t, error: "Unknown action type: " + t };
    }

    function readRequestBody(ex) {
        var br = new BufferedReader(new InputStreamReader(ex.getRequestBody(), StandardCharsets.UTF_8));
        var sb = "";
        var line;
        while ((line = br.readLine()) !== null) {
            sb += line + "\n";
        }
        return sb;
    }

    function parseQuery(rawQuery) {
        var out = {};
        if (!rawQuery) return out;
        var parts = String(rawQuery).split("&");
        for (var i = 0; i < parts.length; i++) {
            var kv = parts[i].split("=");
            if (kv.length >= 1 && kv[0]) {
                out[decodeURIComponent(kv[0])] = kv.length > 1 ? decodeURIComponent(kv[1].replace(/\+/g, " ")) : "";
            }
        }
        return out;
    }

    function sendJson(ex, status, obj) {
        var bytes = new JString(JSON.stringify(obj)).getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "application/json; charset=utf-8");
        ex.sendResponseHeaders(status, bytes.length);
        var os = ex.getResponseBody();
        os.write(bytes);
        os.close();
    }

    var server = HttpServer.create(new InetSocketAddress("127.0.0.1", PORT), 0);
    server.setExecutor(Executors.newCachedThreadPool(new ThreadFactory({
        newThread: function (r) {
            var t = new DaemonThread(r, "AoH2-ModBridge-HTTP");
            t.setDaemon(true);
            return t;
        }
    })));

    server.createContext("/ping", function (ex) {
        try {
            if (!isGdxReady()) {
                sendJson(ex, 200, { ok: true, bridgeVersion: BRIDGE_VERSION, port: PORT, inCampaign: false, initializing: true });
                return;
            }
            var snap = runOnGdxThread(function () {
                return { ok: true, bridgeVersion: BRIDGE_VERSION, port: PORT, inCampaign: isInCampaign() };
            });
            sendJson(ex, 200, snap);
        } catch (e) {
            sendJson(ex, 200, { ok: true, bridgeVersion: BRIDGE_VERSION, port: PORT, inCampaign: false, initializing: true });
        }
    });

    server.createContext("/health", function (ex) {
        sendJson(ex, 200, {
            ok: true,
            bridgeVersion: BRIDGE_VERSION,
            port: PORT,
            gdxReady: isGdxReady(),
            autoRejectPeace: autoRejectPeace,
            peaceOffersRejected: peaceOffersRejected
        });
    });

    server.createContext("/status", function (ex) {
        try {
            if (!isGdxReady()) {
                sendJson(ex, 200, { connected: true, inCampaign: false, initializing: true });
                return;
            }
            sendJson(ex, 200, getStatusSnapshot());
        } catch (e) {
            sendJson(ex, 500, { ok: false, error: String(e) });
        }
    });

    server.createContext("/inspect", function (ex) {
        try {
            if (!isGdxReady()) {
                sendJson(ex, 200, { ok: false, error: "Game is still initializing" });
                return;
            }
            var q = parseQuery(ex.getRequestURI().getRawQuery());
            sendJson(ex, 200, handleInspect(q));
        } catch (e) {
            sendJson(ex, 500, { ok: false, error: String(e) });
        }
    });

    server.createContext("/action", function (ex) {
        try {
            if (!isGdxReady()) {
                sendJson(ex, 200, { ok: false, error: "Game is still initializing" });
                return;
            }
            var body = readRequestBody(ex);
            var payload = JSON.parse(body || "{}");
            var actions = Array.isArray(payload.actions) ? payload.actions : [payload];
            var toastMsg = payload.toast ? String(payload.toast) : "";
            var results = runOnGdxThread(function () {
                var resList = [];
                for (var i = 0; i < actions.length; i++) {
                    resList.push(applySingleAction(actions[i]));
                }
                var toastObj = gf(CFG, "toast");
                if (toastMsg && toastObj) {
                    cm(toastObj, "setInView", toastMsg);
                }
                return resList;
            });
            sendJson(ex, 200, { ok: true, results: results });
        } catch (e) {
            sendJson(ex, 500, { ok: false, error: String(e) });
        }
    });

    var autoRejectThread = new DaemonThread(new Runnable({
        run: function () {
            while (true) {
                try {
                    DaemonThread.sleep(100);
                    if (!autoRejectPeace || !isGdxReady() || autoRejectInFlight) continue;
                    autoRejectInFlight = true;
                    try {
                        Gdx.app.postRunnable(new Runnable({
                            run: function () {
                                try {
                                    ensureGameClasses();
                                    autoRejectPeaceTick();
                                } catch (e) {
                                    // Avoid spamming logs during campaign load/unload transitions
                                } finally {
                                    autoRejectInFlight = false;
                                }
                            }
                        }));
                    } catch (postErr) {
                        autoRejectInFlight = false;
                    }
                } catch (loopErr) {
                    autoRejectInFlight = false;
                }
            }
        }
    }), "AoH2-ModBridge-AutoReject");
    autoRejectThread.setDaemon(true);
    autoRejectThread.start();

    server.start();
    java.lang.System.out.println("[AoH2-ModBridge v" + BRIDGE_VERSION + "] Listening on http://127.0.0.1:" + PORT + " (autoRejectPeace=" + autoRejectPeace + ")");
})();
