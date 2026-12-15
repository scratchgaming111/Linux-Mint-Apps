import child_process from "child_process"
import fs from "fs-extra"
import os from "os"
import path from "path"

export interface WineRunner {
	wineBin: string
	protonScript?: string
	steamRoot?: string
	prefixDir: string
}

let cachedRunner: WineRunner | null | undefined

function findInPath(binaryName: string): string | null {
	const pathEntries = (process.env.PATH || "").split(path.delimiter).filter(Boolean)
	for (const entry of pathEntries) {
		const candidate = path.join(entry, binaryName)
		if (fs.existsSync(candidate)) {
			return candidate
		}
	}
	return null
}

/**
 * Locate Proton's wine binary (preferred because Proton bundles vkd3d/d3d11/vcrun DLLs
 * needed by rpkg-cli.exe and ResourceTool.exe) or fallback to system wine.
 */
export function resolveWineRunner(): WineRunner | null {
	if (cachedRunner !== undefined) {
		return cachedRunner
	}

	const xdgData = process.env.XDG_DATA_HOME || path.join(os.homedir(), ".local", "share")
	const prefixDir = process.env.SMF_WINEPREFIX || path.join(xdgData, "hitman3-smf-linux", "proton-compat")

	if (process.env.SMF_WINE_BIN && fs.existsSync(process.env.SMF_WINE_BIN)) {
		const protonScript = process.env.SMF_PROTON_SCRIPT && fs.existsSync(process.env.SMF_PROTON_SCRIPT) ? process.env.SMF_PROTON_SCRIPT : undefined
		cachedRunner = {
			wineBin: process.env.SMF_WINE_BIN,
			protonScript,
			steamRoot: process.env.STEAM_COMPAT_CLIENT_INSTALL_PATH || path.join(os.homedir(), ".steam", "steam"),
			prefixDir
		}
		return cachedRunner
	}

	const steamRoots = [
		path.join(os.homedir(), ".steam", "steam"),
		path.join(os.homedir(), ".local", "share", "Steam"),
		path.join(os.homedir(), ".steam", "debian-installation"),
		path.join(os.homedir(), ".var", "app", "com.valvesoftware.Steam", "data", "Steam")
	]

	const preferredProtonNames = ["Proton - Experimental", "Proton Hotfix", "Proton 9.0 (Beta)", "Proton 9.0", "Proton 8.0"]

	for (const steamRoot of steamRoots) {
		const commonDir = path.join(steamRoot, "steamapps", "common")
		if (!fs.existsSync(commonDir)) {
			continue
		}

		let entries: string[] = []
		try {
			entries = fs.readdirSync(commonDir)
		} catch {
			continue
		}

		const ordered = [
			...preferredProtonNames.filter((name) => entries.includes(name)),
			...entries.filter((name) => name.toLowerCase().startsWith("proton") && !preferredProtonNames.includes(name)).sort().reverse()
		]

		for (const folder of ordered) {
			const protonDir = path.join(commonDir, folder)
			const wineBin = path.join(protonDir, "files", "bin", "wine")
			const protonScript = path.join(protonDir, "proton")
			if (fs.existsSync(wineBin)) {
				cachedRunner = {
					wineBin,
					protonScript: fs.existsSync(protonScript) ? protonScript : undefined,
					steamRoot,
					prefixDir
				}
				return cachedRunner
			}
		}
	}

	const systemWine = findInPath("wine") || findInPath("wine64")
	if (systemWine) {
		cachedRunner = {
			wineBin: systemWine,
			prefixDir
		}
		return cachedRunner
	}

	cachedRunner = null
	return null
}

let prefixBootstrapped = false

export function ensureWinePrefix(): { wineBin: string; winePrefix: string } {
	const runner = resolveWineRunner()
	if (!runner) {
		throw new Error("Could not find Steam Proton or system Wine to run Third-Party Hitman modding tools (.exe).")
	}

	const winePrefix = runner.protonScript ? path.join(runner.prefixDir, "pfx") : runner.prefixDir
	fs.ensureDirSync(runner.prefixDir)

	if (!prefixBootstrapped) {
		const systemReg = path.join(winePrefix, "system.reg")
		if (!fs.existsSync(systemReg)) {
			if (runner.protonScript) {
				fs.ensureDirSync(winePrefix)
				child_process.execFileSync(runner.protonScript, ["run", "cmd.exe", "/c", "exit"], {
					env: {
						...process.env,
						STEAM_COMPAT_DATA_PATH: runner.prefixDir,
						STEAM_COMPAT_CLIENT_INSTALL_PATH: runner.steamRoot || path.join(os.homedir(), ".steam", "steam"),
						WINEDEBUG: "-all"
					},
					stdio: "ignore"
				})
			} else {
				child_process.execFileSync(runner.wineBin, ["cmd.exe", "/c", "exit"], {
					env: {
						...process.env,
						WINEPREFIX: winePrefix,
						WINEDEBUG: "-all"
					},
					stdio: "ignore"
				})
			}
		}
		prefixBootstrapped = true
	}

	return { wineBin: runner.wineBin, winePrefix }
}

export function toWinePath(unixPath: string): string {
	if (process.platform === "win32") {
		return unixPath
	}
	if (/^[a-zA-Z]:[\\/]/.test(unixPath)) {
		return unixPath
	}
	if (unixPath.startsWith("/")) {
		return `Z:${unixPath.replace(/\//g, "\\")}`
	}
	return unixPath
}

export function convertQuotedLinuxPaths(command: string): string {
	if (process.platform === "win32") {
		return command
	}
	return command.replace(/"(\/[^"]+)"/g, (_, p: string) => `"${toWinePath(p)}"`)
}

export function tokenizeCommand(command: string): string[] {
	const tokens: string[] = []
	let current = ""
	let inQuotes = false

	for (let i = 0; i < command.length; i++) {
		const ch = command[i]
		if (ch === '"') {
			inQuotes = !inQuotes
		} else if (!inQuotes && /\s/.test(ch)) {
			if (current.length > 0) {
				tokens.push(current)
				current = ""
			}
		} else {
			current += ch
		}
	}

	if (current.length > 0) {
		tokens.push(current)
	}

	return tokens
}

function resolveExecutableToken(token: string): { kind: "native" | "wine"; binPath: string } {
	const normalized = token.replace(/\\/g, "/")
	const base = path.basename(normalized).toLowerCase()

	if (base === "7z" || base === "7z.exe") {
		const native7z = findInPath("7z") || findInPath("7za")
		if (native7z) {
			return { kind: "native", binPath: native7z }
		}
	}

	if (base === "xdelta3" || base === "xdelta3.exe") {
		const nativeXdelta = findInPath("xdelta3")
		if (nativeXdelta) {
			return { kind: "native", binPath: nativeXdelta }
		}
	}

	const candidates = [
		path.resolve(process.cwd(), normalized),
		path.resolve(process.cwd(), `${normalized}.exe`),
		path.join(process.cwd(), "Third-Party", path.basename(normalized)),
		path.join(process.cwd(), "Third-Party", `${path.basename(normalized)}.exe`)
	]

	for (const candidate of candidates) {
		if (fs.existsSync(candidate)) {
			return { kind: "wine", binPath: candidate }
		}
	}

	return { kind: "wine", binPath: normalized }
}

function prepareInvocation(command: string): { bin: string; args: string[]; env: NodeJS.ProcessEnv } {
	const tokens = tokenizeCommand(command)
	if (tokens.length === 0) {
		throw new Error("Empty tool command")
	}

	const [exeToken, ...rawArgs] = tokens
	const resolved = resolveExecutableToken(exeToken)

	if (resolved.kind === "native") {
		return {
			bin: resolved.binPath,
			args: rawArgs,
			env: process.env
		}
	}

	const { wineBin, winePrefix } = ensureWinePrefix()
	const wineArgs = rawArgs.map((arg) => (arg.startsWith("/") ? toWinePath(arg) : arg))

	return {
		bin: wineBin,
		args: [resolved.binPath, ...wineArgs],
		env: {
			...process.env,
			WINEPREFIX: winePrefix,
			WINEDEBUG: "-all"
		}
	}
}

export function execToolSync(command: string, stdio: child_process.StdioOptions = ["pipe", "pipe", "inherit"]): void {
	if (process.platform === "win32") {
		child_process.execSync(command, { stdio })
		return
	}

	const { bin, args, env } = prepareInvocation(command)
	child_process.execFileSync(bin, args, { stdio, env })
}

export function execToolAsync(command: string): Promise<number | null> {
	if (process.platform === "win32") {
		return new Promise((resolve) => {
			const child = child_process.exec(command)
			child.stdout?.pipe(process.stdout)
			child.stderr?.pipe(process.stderr)
			child.on("close", resolve)
		})
	}

	const { bin, args, env } = prepareInvocation(command)
	return new Promise((resolve, reject) => {
		const child = child_process.spawn(bin, args, { env })
		child.stdout?.pipe(process.stdout)
		child.stderr?.pipe(process.stderr)
		child.on("error", reject)
		child.on("close", resolve)
	})
}

export function spawnRpkgInteractive(): child_process.ChildProcessWithoutNullStreams {
	const rpkgBase = path.join(process.cwd(), "Third-Party", "rpkg-cli")
	if (process.platform === "win32") {
		return child_process.spawn(rpkgBase, ["-i"])
	}

	const { wineBin, winePrefix } = ensureWinePrefix()
	const exePath = fs.existsSync(`${rpkgBase}.exe`) ? `${rpkgBase}.exe` : rpkgBase
	return child_process.spawn(wineBin, [exePath, "-i"], {
		env: {
			...process.env,
			WINEPREFIX: winePrefix,
			WINEDEBUG: "-all"
		}
	})
}

/**
 * Create executable shims for Third-Party Windows executables (e.g. ResourceTool.exe, rpkg-cli.exe)
 * and prepend them to PATH so legacy QuickEntity JS scripts invoking them without a directory work on Linux.
 */
export function ensureLinuxToolShims(): void {
	if (process.platform === "win32") {
		return
	}

	const shimDir = path.join(process.cwd(), ".smf-linux-shims")
	fs.ensureDirSync(shimDir)

	const { wineBin, winePrefix } = ensureWinePrefix()
	const tools = ["ResourceTool.exe", "rpkg-cli.exe", "OREStool.exe", "HMLanguageTools.exe", "HMTextureTools.exe", "h6xtea.exe", "quickentity-3.exe", "quickentity-rs.exe", "xdelta3.exe"]

	for (const tool of tools) {
		const targetExe = path.join(process.cwd(), "Third-Party", tool)
		if (!fs.existsSync(targetExe)) {
			continue
		}

		const shimPath = path.join(shimDir, tool)
		const script = `#!/usr/bin/env bash
set -euo pipefail
args=()
for arg in "$@"; do
  if [[ "$arg" == /* ]]; then
    args+=("Z:\${arg//\\//\\\\}")
  else
    args+=("$arg")
  fi
done
export WINEPREFIX=${JSON.stringify(winePrefix)}
export WINEDEBUG=-all
exec ${JSON.stringify(wineBin)} ${JSON.stringify(targetExe)} "\${args[@]}"
`
		fs.writeFileSync(shimPath, script, { mode: 0o755 })
	}

	const currentPath = process.env.PATH || ""
	if (!currentPath.split(path.delimiter).includes(shimDir)) {
		process.env.PATH = `${shimDir}${path.delimiter}${currentPath}`
	}
}
