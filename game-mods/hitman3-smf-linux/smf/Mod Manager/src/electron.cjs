const windowStateManager = require("electron-window-state")
const contextMenu = require("electron-context-menu")
const { app, BrowserWindow, ipcMain, dialog } = require("electron")
const childProcess = require("child_process")
const serve = require("electron-serve")
const fs = require("fs")
const path = require("path")

if (process.platform === "linux") {
	app.commandLine.appendSwitch("no-sandbox")
	app.commandLine.appendSwitch("disable-gpu-sandbox")
}

const dev = !app.isPackaged
if (dev) {
	try {
		require("electron-reloader")(module)
	} catch (e) {
		console.error(e)
	}
}

const serveURL = serve({ directory: "." })
const port = process.env.PORT || 3000
/** @type BrowserWindow | null */
let mainWindow = null

function hasDeployEntrypoint(baseDir = "..") {
	return (
		fs.existsSync(path.join(baseDir, "Deploy.exe")) ||
		fs.existsSync(path.join(baseDir, "Deploy")) ||
		fs.existsSync(path.join(baseDir, "compiled", "main.js"))
	)
}

function extractLaunchDirective(argv) {
	const args = argv || []
	let openMods = false
	const modFiles = []

	for (let i = 0; i < args.length; i++) {
		const arg = args[i]
		if (!arg) continue
		if (arg === "--open-mods") {
			openMods = true
		} else if (arg.startsWith("--install-mod=")) {
			const p = arg.slice("--install-mod=".length)
			if (p && fs.existsSync(p)) {
				modFiles.push(path.resolve(p))
			}
		} else if (arg === "--install-mod" && args[i + 1]) {
			const p = args[i + 1]
			if (fs.existsSync(p)) {
				modFiles.push(path.resolve(p))
			}
			i++
		} else if (/\.(zip|7z|rar|rpkg)$/i.test(arg) && fs.existsSync(arg)) {
			modFiles.push(path.resolve(arg))
		}
	}

	return { openMods: openMods || modFiles.length > 0, modFiles }
}

function buildTargetRoute(argv) {
	const lastArg = argv[argv.length - 1]
	if (lastArg && lastArg.startsWith("simple-mod-framework://")) {
		const target = lastArg.replace("simple-mod-framework://", "")
		if (target.startsWith("install/")) {
			return "/modList?urlScheme=" + encodeURIComponent(target.replace("install/", ""))
		}
		if (target.startsWith("open-docs-page/")) {
			return "/docs/" + target.replace("open-docs-page/", "")
		}
	}

	const directive = extractLaunchDirective(argv)
	if (directive.modFiles.length > 0) {
		return "/modList?installMod=" + encodeURIComponent(JSON.stringify(directive.modFiles))
	}
	if (directive.openMods) {
		return "/modList"
	}
	return "/"
}

function createWindow() {
	if (process.env.SMF_HOME && fs.existsSync(path.join(process.env.SMF_HOME, "config.json"))) {
		const targetDir = path.join(process.env.SMF_HOME, "Mod Manager")
		if (fs.existsSync(targetDir)) {
			process.chdir(targetDir)
		} else {
			process.chdir(process.env.SMF_HOME)
		}
	} else if (!hasDeployEntrypoint("..")) {
		process.chdir(path.dirname(app.getPath("exe")))
		app.relaunch({ execPath: app.getPath("exe"), args: process.argv })
		app.exit()
	}

	let windowState = windowStateManager({
		defaultWidth: 1100,
		defaultHeight: 740
	})

	const win = new BrowserWindow({
		title: "Simple Mod Framework",
		show: false,
		backgroundColor: "#161616",
		webPreferences: {
			contextIsolation: true,
			nodeIntegration: true,
			spellcheck: false,
			webSecurity: false,
			preload: require("path").join(__dirname, "preload.cjs")
		},
		x: windowState.x,
		y: windowState.y,
		width: windowState.width,
		height: windowState.height
	})

	windowState.manage(win)

	win.once("ready-to-show", () => {
		win.show()
		win.focus()
	})

	win.webContents.on("console-message", (_event, level, message, line, sourceId) => {
		if (level >= 2) {
			console.error(`[Renderer:${level}] ${message} (${sourceId}:${line})`)
		}
	})

	win.on("close", () => {
		windowState.saveState(win)
	})

	return win
}

function loadVite(routePath = "/") {
	if (!mainWindow) return
	mainWindow.loadURL(`http://localhost:${port}${routePath}`).catch((e) => {
		console.log("Error loading URL, retrying", e)
		setTimeout(() => {
			loadVite(routePath)
		}, 200)
	})
}

function createMainWindow() {
	mainWindow = createWindow()
	mainWindow.once("closed", () => {
		mainWindow = null
	})

	const initialRoute = buildTargetRoute(process.argv)
	if (dev) {
		loadVite(initialRoute)
	} else if (initialRoute === "/") {
		serveURL(mainWindow)
	} else {
		mainWindow.loadURL(`app://-${initialRoute}`).catch(() => {
			serveURL(mainWindow)
		})
	}
}

if (process.defaultApp) {
	if (process.argv.length >= 2) {
		app.setAsDefaultProtocolClient("simple-mod-framework", process.execPath, [path.resolve(process.argv[1])])
	}
} else {
	app.setAsDefaultProtocolClient("simple-mod-framework")
}

const lock = app.requestSingleInstanceLock()

if (!lock) {
	app.quit()
} else {
	app.on("second-instance", (event, commandLine) => {
		if (mainWindow) {
			if (mainWindow.isMinimized()) mainWindow.restore()
			mainWindow.show()
			mainWindow.focus()

			const last = commandLine[commandLine.length - 1]
			if (last && last.startsWith("simple-mod-framework://")) {
				mainWindow.webContents.send("urlScheme", last.replace("simple-mod-framework://", ""))
			} else {
				const launchDirective = extractLaunchDirective(commandLine)
				if (launchDirective.modFiles.length > 0) {
					mainWindow.webContents.send("installModFiles", launchDirective.modFiles)
				} else if (launchDirective.openMods) {
					mainWindow.webContents.send("openModsPage")
				}
			}
		}
	})

	contextMenu({
		showLookUpSelection: false,
		showSearchWithGoogle: false,
		showCopyImage: false
	})

	app.once("ready", createMainWindow)
	app.on("activate", () => {
		if (!mainWindow) {
			createMainWindow()
		}
	})
	app.on("window-all-closed", () => {
		if (process.platform !== "darwin") {
			app.quit()
			setTimeout(() => app.exit(0), 400)
		}
	})
}

ipcMain.on("deploy", () => {
	const childProcess = require("child_process")
	let deployProcess

	if (process.platform === "win32" && fs.existsSync(path.join("..", "Deploy.exe"))) {
		deployProcess = childProcess.spawn("Deploy.exe --doNotPause --colors", ["--doNotPause --colors"], {
			shell: true,
			cwd: ".."
		})
	} else if (fs.existsSync(path.join("..", "Deploy"))) {
		deployProcess = childProcess.spawn(path.resolve("..", "Deploy"), ["--doNotPause", "--colors"], {
			cwd: ".."
		})
	} else {
		const nodeBin = process.env.SMF_NODE_BIN && fs.existsSync(process.env.SMF_NODE_BIN) ? process.env.SMF_NODE_BIN : process.execPath
		const env = { ...process.env }
		if (nodeBin === process.execPath) {
			env.ELECTRON_RUN_AS_NODE = "1"
		}
		deployProcess = childProcess.spawn(nodeBin, [path.resolve("..", "compiled", "main.js"), "--doNotPause", "--colors"], {
			cwd: "..",
			env
		})
	}

	let deployOutput = ""

	if (mainWindow) {
		mainWindow.webContents.send("frameworkDeployModalOpen")
	}

	deployProcess.stdout.on("data", (data) => {
		deployOutput += String(data)
		if (mainWindow) mainWindow.webContents.send("frameworkDeployOutput", deployOutput)
	})

	deployProcess.stderr.on("data", (data) => {
		deployOutput += String(data)
		if (mainWindow) mainWindow.webContents.send("frameworkDeployOutput", deployOutput)
	})

	deployProcess.on("close", () => {
		if (mainWindow) mainWindow.webContents.send("frameworkDeployFinished")
	})
})

ipcMain.handle("extractArchive", (_event, archivePath, outputDir) => {
	return new Promise((resolve, reject) => {
		const resolvedArchive = path.resolve(archivePath)
		const resolvedOut = path.resolve(outputDir)

		let bin = path.resolve("..", "Third-Party", "7z.exe")
		if (process.platform === "linux") {
			bin = ["7z", "7za"].find((candidate) => {
				try {
					childProcess.execFileSync("which", [candidate], { stdio: "ignore" })
					return true
				} catch {
					return false
				}
			})
			if (!bin) {
				reject(new Error("Could not find 7z or 7za on Linux to extract archive."))
				return
			}
		}

		const child = childProcess.spawn(bin, ["x", resolvedArchive, "-aoa", "-y", `-o${resolvedOut}`])
		let stderr = ""
		child.stderr?.on("data", (data) => {
			stderr += String(data)
		})
		child.on("error", reject)
		child.on("close", (code) => {
			if (code === 0) {
				resolve(true)
			} else {
				reject(new Error(stderr.trim() || `7z exited with code ${code}`))
			}
		})
	})
})

ipcMain.on("modFileOpenDialog", async () => {
	if (!mainWindow) return
	const res = await dialog.showOpenDialog(mainWindow, {
		title: "Add a mod file",
		buttonLabel: "Select",
		filters: [{ name: "Mod Files", extensions: ["zip", "7z", "rar", "rpkg"] }],
		properties: ["openFile", "multiSelections", "dontAddToRecent"]
	})
	mainWindow.webContents.send("modFileOpenDialogResult", res.canceled ? undefined : res.filePaths)
})

ipcMain.on("runtimePackageOpenDialog", async () => {
	if (!mainWindow) return
	const res = await dialog.showOpenDialog(mainWindow, {
		title: "Select an RPKG file",
		buttonLabel: "Select",
		filters: [{ name: "RPKG Files", extensions: ["rpkg"] }],
		properties: ["openFile", "dontAddToRecent"]
	})
	mainWindow.webContents.send("runtimePackageOpenDialogResult", res.canceled ? undefined : res.filePaths)
})

ipcMain.on("imageOpenDialog", async () => {
	if (!mainWindow) return
	const res = await dialog.showOpenDialog(mainWindow, {
		title: "Select an image",
		buttonLabel: "Select",
		filters: [{ name: "Image Files", extensions: ["png", "jpg", "apng", "gif", "webp", "svg", "jpeg", "jfif"] }],
		properties: ["openFile", "dontAddToRecent"]
	})
	mainWindow.webContents.send("imageOpenDialogResult", res.canceled ? undefined : res.filePaths)
})

ipcMain.on("relaunchApp", () => {
	app.relaunch()
	app.exit()
})
