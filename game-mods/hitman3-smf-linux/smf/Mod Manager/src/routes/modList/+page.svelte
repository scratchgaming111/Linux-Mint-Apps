<script lang="ts">
	import { scale, fade } from "svelte/transition"
	import { flip } from "svelte/animate"

	import json5 from "json5"
	import { Button, CodeSnippet, InlineNotification, Modal, ProgressBar, Search } from "carbon-components-svelte"
	import AnsiToHTML from "ansi-to-html"
	import throttle from "lodash/throttle"

	const convertAnsi = new AnsiToHTML({
		newline: true,
		escapeXML: true,
		colors: {
			// Qualia by u/starlig-ht, slightly modified for background colour
			"0": "#101010",
			"1": "#EFA6A2",
			"2": "#80C990",
			"3": "#C8C874",
			"4": "#A3B8EF",
			"5": "#E6A3DC",
			"6": "#50CACD",
			"7": "#808080",
			"8": "#878787",
			"9": "#E0AF85",
			"10": "#5ACCAF",
			"11": "#C8C874",
			"12": "#CCACED",
			"13": "#F2A1C2",
			"14": "#74C3E4",
			"15": "#C0C0C0"
		},
		fg: "#f4f4f4",
		bg: "#262626"
	})

	import { getAllMods, getConfig, mergeConfig, getManifestFromModID, modIsFramework, getModFolder, sortMods, validateModFolder, extractArchiveAsync, clearModCaches } from "$lib/utils"
	import Mod from "$lib/Mod.svelte"
	import TextInputModal from "$lib/TextInputModal.svelte"
	import { goto } from "$app/navigation"

	import Add from "carbon-icons-svelte/lib/Add.svelte"
	import AddAlt from "carbon-icons-svelte/lib/AddAlt.svelte"
	import SubtractAlt from "carbon-icons-svelte/lib/SubtractAlt.svelte"
	import Rocket from "carbon-icons-svelte/lib/Rocket.svelte"
	import Settings from "carbon-icons-svelte/lib/Settings.svelte"
	import TrashCan from "carbon-icons-svelte/lib/TrashCan.svelte"
	import Close from "carbon-icons-svelte/lib/Close.svelte"
	import CloudUpload from "carbon-icons-svelte/lib/CloudUpload.svelte"
	import Filter from "carbon-icons-svelte/lib/Filter.svelte"
	import { OptionType } from "../../../../src/types"
	import { page } from "$app/stores"
	import SortableList from "$lib/SortableList.svelte"

	let enabledMods: { value: string }[] = [],
		disabledMods: { value: string }[] = []

	let deleteModModalOpen = false
	let deleteModInProgress: string

	let forceModListsUpdate: number = Math.random()

	$: enabledMods = getConfig().loadOrder.map((a) => {
		return { value: a, dummy: forceModListsUpdate }
	})

	$: disabledMods = getAllMods()
		.filter((a) => !getConfig().loadOrder.includes(a))
		.sort((a, b) => (modIsFramework(a) ? getManifestFromModID(a).name : a).localeCompare(modIsFramework(b) ? getManifestFromModID(b).name : b, undefined, { numeric: true, sensitivity: "base" }))
		.map((a) => {
			return { value: a, dummy: forceModListsUpdate }
		})

	let changed = false

	let showDropHint = false
	let dependencyCycleModalOpen = false
	let frameworkDeployModalOpen = false
	let deployOutput = ""
	let deployOutputHTML = ""
	let deployDiagnostics: string[] = []
	let deployFinished = false

	window.ipc.receive("frameworkDeployModalOpen", () => {
		frameworkDeployModalOpen = true
	})

	const convertOutputToHTML = throttle(() => {
		deployOutputHTML = convertAnsi.toHtml(deployOutput)

		if (deployDiagnostics.length < 20) {
			deployDiagnostics = deployOutput.split(/\r?\n/).filter((a) => a.match(/.*WARN.*?\t/) || a.match(/.*ERROR.*?\t/))
		}

		setTimeout(() => {
			document.getElementById("deployOutputElement")?.children[0].scrollIntoView(false)
		}, 100)
	}, 500)

	window.ipc.receive("frameworkDeployOutput", (output: string) => {
		deployOutput = output
		convertOutputToHTML()
	})

	window.ipc.receive("frameworkDeployFinished", () => {
		deployFinished = true
	})

	let modDropQueue: string[] = []
	let dragDepth = 0

	function hasExternalFiles(dt: DataTransfer | null | undefined): boolean {
		if (!dt) return false
		if ((dt.files?.length ?? 0) > 0) return true
		const types = dt.types
		if (types) {
			for (let i = 0; i < types.length; i++) {
				if (types[i] === "Files" || types[i] === "text/uri-list") return true
			}
		}
		return false
	}

	function extractDroppedPaths(dt: DataTransfer | null | undefined): string[] {
		if (!dt) return []
		const fromFiles = Array.from(dt.files || [])
			.map((f: any) => window.getDroppedFilePath(f) || f.path)
			.filter(Boolean)
		if (fromFiles.length > 0) {
			return fromFiles
		}

		// Fallback for Linux/X11 file managers that populate text/uri-list
		const uriList = dt.getData("text/uri-list") || dt.getData("text/plain") || ""
		const parsed: string[] = []
		for (const rawLine of uriList.split(/\r?\n/)) {
			const line = rawLine.trim()
			if (!line || line.startsWith("#")) continue
			if (line.startsWith("file://")) {
				try {
					parsed.push(decodeURIComponent(new URL(line).pathname))
				} catch {}
			} else if (line.startsWith("/")) {
				parsed.push(line)
			}
		}
		return parsed
	}

	function enqueueModFiles(paths: string[]) {
		const validPaths = paths.filter((p) => p && window.fs.existsSync(p))
		if (!validPaths.length) return
		modDropQueue.push(...validPaths)
		if (!modFilePath) {
			processNextQueuedMod()
		}
	}

	function processNextQueuedMod() {
		if (modDropQueue.length > 0) {
			modFilePath = modDropQueue.shift()!
			addMod()
		} else {
			modFilePath = ""
		}
	}

	function installStagedFrameworkMods() {
		const stagedFolders = window.fs
			.readdirSync("./staging")
			.filter((a) => window.fs.existsSync(window.path.join("./staging", a, "manifest.json")))

		for (const folder of stagedFolders) {
			window.fs.moveSync(window.path.join("./staging", folder), window.path.join("..", "Mods", folder), { overwrite: true })
		}

		const addedIds = stagedFolders.map((a) => json5.parse(window.fs.readFileSync(window.path.join("..", "Mods", a, "manifest.json"), "utf8")).id)

		mergeConfig({
			knownMods: Array.from(new Set([...getConfig().knownMods, ...addedIds]))
		})
		window.fs.removeSync("./staging")
	}

	function refreshModListsInPlace() {
		clearModCaches()
		changed = changed
		forceModListsUpdate = Math.random()
	}

	function finishOrContinueModInstall() {
		if (modDropQueue.length > 0) {
			processNextQueuedMod()
		} else {
			modFilePath = ""
			refreshModListsInPlace()
		}
	}

	function handleWindowDrop(event: DragEvent) {
		if (!hasExternalFiles(event.dataTransfer)) return
		event.preventDefault()
		event.stopPropagation()
		dragDepth = 0
		showDropHint = false
		const files = extractDroppedPaths(event.dataTransfer)
		if (!files.length) return
		enqueueModFiles(files)
	}

	function handleWindowDragOver(event: DragEvent) {
		if (!showDropHint && !hasExternalFiles(event.dataTransfer)) return
		event.preventDefault()
		event.stopPropagation()
		if (event.dataTransfer) {
			event.dataTransfer.dropEffect = "copy"
		}
		if (!showDropHint) {
			showDropHint = true
		}
	}

	function handleWindowDragEnter(event: DragEvent) {
		if (!hasExternalFiles(event.dataTransfer)) return
		event.preventDefault()
		dragDepth += 1
		if (!showDropHint) {
			showDropHint = true
		}
	}

	function handleWindowDragLeave(event: DragEvent) {
		if (!showDropHint) return
		dragDepth = Math.max(0, dragDepth - 1)
		if (dragDepth === 0 || event.relatedTarget == null) {
			dragDepth = 0
			showDropHint = false
		}
	}

	let modNameInputModal: TextInputModal
	let modNameInputModalOpen = false

	let rpkgModExtractionInProgress = false
	let frameworkModExtractionInProgress = false

	let invalidFrameworkZipModalOpen = false

	let invalidModModalOpen = false

	let invalidFrameworkModModalOpen = false
	let modValidationError = ""

	let modFilePath = ""

	let rpkgsToInstall: { path: string; chunk: string }[]
	let rpkgModName: string

	let frameworkModScriptsWarningOpen = false
	let frameworkModPeacockPluginsWarningOpen = false

	function normalizeStagedFrameworkLayout() {
		// Handle archives where manifest.json is directly in root
		if (window.fs.existsSync(window.path.join("./staging", "manifest.json"))) {
			let folderName = window.path.basename(modFilePath, window.path.extname(modFilePath)) || "Mod"
			try {
				const parsed = json5.parse(window.fs.readFileSync(window.path.join("./staging", "manifest.json"), "utf8"))
				if (parsed?.id) folderName = String(parsed.id)
			} catch {}
			const tempWrap = "./staging_wrap"
			window.fs.emptyDirSync(tempWrap)
			window.fs.moveSync("./staging", window.path.join(tempWrap, folderName), { overwrite: true })
			window.fs.moveSync(tempWrap, "./staging", { overwrite: true })
			return
		}

		// Handle archives with a single wrapper directory containing mod folders
		const topEntries = window.fs.readdirSync("./staging").filter((a) => !a.startsWith("."))
		if (
			topEntries.length === 1 &&
			window.isDirectory(window.path.join("./staging", topEntries[0])) &&
			!window.fs.existsSync(window.path.join("./staging", topEntries[0], "manifest.json"))
		) {
			const wrapper = window.path.join("./staging", topEntries[0])
			const innerEntries = window.fs.readdirSync(wrapper)
			if (innerEntries.some((a) => window.fs.existsSync(window.path.join(wrapper, a, "manifest.json")))) {
				const tempWrap = "./staging_wrap"
				window.fs.emptyDirSync(tempWrap)
				for (const inner of innerEntries) {
					window.fs.moveSync(window.path.join(wrapper, inner), window.path.join(tempWrap, inner), { overwrite: true })
				}
				window.fs.removeSync("./staging")
				window.fs.moveSync(tempWrap, "./staging", { overwrite: true })
			}
		}
	}

	async function addMod() {
		if (modFilePath.toLowerCase().endsWith(".rpkg")) {
			let chunk = "chunk0"
			
			let result = [...modFilePath.matchAll(/(chunk[0-9]*)/g)]
			if (result.length) {
				chunk = result[0][1]
			}

			rpkgsToInstall = [{ path: modFilePath, chunk }]

			modNameInputModalOpen = true
		} else {
			try {
				frameworkModExtractionInProgress = true
				await new Promise((resolve) => setTimeout(resolve, 20))
				window.fs.emptyDirSync("./staging")
				await extractArchiveAsync(modFilePath, "./staging")
				normalizeStagedFrameworkLayout()
			} catch (err) {
				console.error("[SMF] Extract error:", err)
				frameworkModExtractionInProgress = false
				rpkgModExtractionInProgress = false
				modValidationError = String(err)
				invalidModModalOpen = true
				modFilePath = ""
				return
			}

			const topDirs = window.fs
				.readdirSync("./staging")
				.filter((a) => window.isDirectory(window.path.join("./staging", a)))

			if (topDirs.length > 0 && topDirs.every((a) => window.fs.existsSync(window.path.join("./staging", a, "manifest.json")))) {
				// framework mod (remove stray root readme/info files if any)
				for (const entry of window.fs.readdirSync("./staging")) {
					const full = window.path.join("./staging", entry)
					if (window.isFile(full) && /\.(txt|md)$/i.test(entry)) {
						window.fs.removeSync(full)
					}
				}

				frameworkModExtractionInProgress = true

				if (window.klaw("./staging", { depthLimit: 0, nodir: true }).length) {
					frameworkModExtractionInProgress = false
					invalidFrameworkZipModalOpen = true
					modFilePath = ""
					return
				}

				try {
					window.fs.readdirSync("./staging").forEach((a) => json5.parse(window.fs.readFileSync(window.path.join("./staging", a, "manifest.json"), "utf8")))
				} catch (e) {
					console.error("[SMF] Manifest parse error:", e)
					frameworkModExtractionInProgress = false
					invalidModModalOpen = true
					modFilePath = ""
					return
				}

				for (const modFolder of window.fs.readdirSync("./staging").map((a) => window.path.join("./staging", a))) {
					const modValidation = validateModFolder(modFolder)
					if (!modValidation[0]) {
						frameworkModExtractionInProgress = false
						invalidFrameworkModModalOpen = true
						modValidationError = modValidation[1]
						modFilePath = ""
						return
					}
				}

				if (
					window.fs
						.readdirSync("./staging")
						.some(
							(a) =>
								json5.parse(window.fs.readFileSync(window.path.join("./staging", a, "manifest.json"), "utf8")).scripts ||
								json5.parse(window.fs.readFileSync(window.path.join("./staging", a, "manifest.json"), "utf8")).options?.some((b) => b.scripts)
						)
				) {
					frameworkModExtractionInProgress = false

					frameworkModScriptsWarningOpen = true
				} else {
					if (
						window.fs
							.readdirSync("./staging")
							.some(
								(a) =>
									json5.parse(window.fs.readFileSync(window.path.join("./staging", a, "manifest.json"), "utf8")).peacockPlugins ||
									json5.parse(window.fs.readFileSync(window.path.join("./staging", a, "manifest.json"), "utf8")).options?.some((b) => b.peacockPlugins)
							)
					) {
						frameworkModExtractionInProgress = false

						frameworkModPeacockPluginsWarningOpen = true
					} else {
						installStagedFrameworkMods()

						frameworkModExtractionInProgress = false

						finishOrContinueModInstall()
					}
				}
			} else {
				const stagingFileList = window.klaw("./staging", { nodir: true })
				rpkgsToInstall = []

				if (stagingFileList.some((a) => a.path.toLowerCase().endsWith(".rpkg"))) {
					for (const file of stagingFileList.filter((a) => a.path.toLowerCase().endsWith(".rpkg"))) {
						let chunk = "chunk0"

						let result = [...file.path.matchAll(/(chunk[0-9]*)/g)]
						if (result.length) {
							chunk = result[0][1]
						}

						rpkgsToInstall.push({ path: file.path, chunk })
					}
				} else {
					frameworkModExtractionInProgress = false
					invalidModModalOpen = true
					modFilePath = ""
					return
				}

				frameworkModExtractionInProgress = false
				modNameInputModalOpen = true
			}
		}
	}

	function openAddModDialog() {
		window.ipc.send("modFileOpenDialog")

		window.ipc.receiveOnce("modFileOpenDialogResult", (modFilePopupResult: string[] | undefined) => {
			if (!modFilePopupResult || !modFilePopupResult.length) {
				return
			}

			enqueueModFiles(modFilePopupResult)
		})
	}

	async function installRPKGMod() {
		rpkgModExtractionInProgress = true
		await new Promise((resolve) => setTimeout(resolve, 20))

		for (const file of rpkgsToInstall) {
			window.fs.ensureDirSync(window.path.join("..", "Mods", rpkgModName, file.chunk))
			const dest = window.path.join("..", "Mods", rpkgModName, file.chunk, window.path.basename(file.path))
			if (file.path.includes("staging")) {
				window.fs.moveSync(file.path, dest, { overwrite: true })
			} else {
				window.fs.copyFileSync(file.path, dest)
			}
		}

		mergeConfig({ knownMods: [...getConfig().knownMods, rpkgModName] })

		window.fs.removeSync("./staging")

		rpkgModExtractionInProgress = false

		finishOrContinueModInstall()
	}

	let displayExtractedModsDialog = false
	const extractedMods: string[] = []

	if (!getConfig().developerMode) {
		// If no mods are known
		if (getConfig().knownMods.length == 0) {
			// Assume all mods are installed correctly
			mergeConfig({ knownMods: getAllMods() })
		}

		for (const mod of getAllMods()) {
			if (!getConfig().knownMods.includes(mod)) {
				extractedMods.push(getManifestFromModID(mod).name)
				displayExtractedModsDialog = true

				mergeConfig({ knownMods: [...getConfig().knownMods, mod] })
			}
		}
	}

	let uploadedLogURL = ""
	let uploadLogModalOpen = false
	let uploadLogFailedModalOpen = false

	let availableModFilter = ""
	let enabledModFilter = ""

	let autoInstallDownloading = false
	let autoInstallDownloadProgress = 0
	let autoInstallDownloadSize = 0
	let autoInstallModName = ""
	let autoInstallModalOpen = false

	$: if ($page.url.searchParams.get("installMod")) {
		const rawParam = $page.url.searchParams.get("installMod")!
		try {
			const parsed = JSON.parse(rawParam)
			enqueueModFiles(Array.isArray(parsed) ? parsed : [String(parsed)])
		} catch {
			enqueueModFiles([rawParam])
		}
	}

	$: if ($page.url.searchParams.get("urlScheme")) {
		;(async () => {
			let chunksAll

			try {
				autoInstallDownloading = true

				const response = await fetch($page.url.searchParams.get("urlScheme")!)
				const reader = response.body!.getReader()

				autoInstallDownloadSize = +response.headers.get("Content-Length")!

				let receivedLength = 0
				let chunks = []
				while (true) {
					const { done, value } = await reader.read()

					if (done) {
						break
					}

					chunks.push(value)
					receivedLength += value.length

					autoInstallDownloadProgress = receivedLength
				}

				chunksAll = new Uint8Array(receivedLength)
				let position = 0
				for (let chunk of chunks) {
					chunksAll.set(chunk, position)
					position += chunk.length
				}
			} catch (e) {
				window.alert("Couldn't download the mod! Check your internet connection, or contact the mod author for help.\n\n" + e)
				autoInstallDownloading = false
				return
			}

			window.fs.writeFileSync("./tempArchive", chunksAll)

			window.fs.emptyDirSync("./staging")
			await extractArchiveAsync("./tempArchive", "./staging")

			autoInstallDownloading = false
			autoInstallModName = json5.parse(window.fs.readFileSync(window.path.join("./staging", window.fs.readdirSync("./staging")[0], "manifest.json"), "utf8")).name
			autoInstallModalOpen = true
		})()
	}
</script>

<svelte:window
	on:drop={handleWindowDrop}
	on:dragover={handleWindowDragOver}
	on:dragenter={handleWindowDragEnter}
	on:dragleave={handleWindowDragLeave}
/>

<div class="mb-3 px-3 py-2 rounded bg-neutral-800/80 border border-neutral-700 text-sm text-neutral-200 flex items-center justify-between">
	<span>Tip: Drag and drop <code>.zip</code>, <code>.7z</code>, <code>.rar</code>, or <code>.rpkg</code> mod files anywhere onto this window to install them, then enable &amp; click <b>Apply</b>.</span>
</div>
<div class="grid grid-cols-2 gap-4 w-full mb-16">
	<div class="w-full">
		<div class="flex gap-4 items-center justify-center" transition:scale>
			<h1 class="flex-grow">Available Mods</h1>
			<div>
				<Search icon={Filter} placeholder="Filter available mods" bind:value={availableModFilter} />
			</div>
			<Button
				kind="primary"
				icon={Add}
				on:click={() => {
					openAddModDialog()
				}}
			>
				Add a Mod
			</Button>
		</div>
		<br />
		<div class="h-[90vh] overflow-y-auto">
			{#each disabledMods.filter((a) => ((modIsFramework(a.value) ? getManifestFromModID(a.value).name : a.value) + (modIsFramework(a.value) ? getManifestFromModID(a.value).description : ""))
					.toLowerCase()
					.includes(availableModFilter.toLowerCase())) as item (item.value)}
				<div animate:flip={{ duration: 300 }}>
					<div transition:scale>
						<Mod
							isFrameworkMod={modIsFramework(item.value)}
							manifest={modIsFramework(item.value) ? getManifestFromModID(item.value) : undefined}
							rpkgModName={!modIsFramework(item.value) ? item.value : undefined}
						>
							<Button
								kind="primary"
								icon={AddAlt}
								on:click={() => {
									mergeConfig({
										loadOrder: [...getConfig().loadOrder, item.value]
									})
									changed = true
									forceModListsUpdate = Math.random()
								}}
							>
								Enable
							</Button>
							<Button
								kind="danger"
								icon={TrashCan}
								on:click={() => {
									deleteModInProgress = item.value
									deleteModModalOpen = true
								}}
							>
								Delete
							</Button>
						</Mod>
					</div>
					<br />
				</div>
			{/each}
		</div>
	</div>
	<div class="w-full">
		<div class="flex gap-4 items-center justify-center" transition:scale>
			<h1 class="flex-grow">{changed && !deployFinished ? "To Be Applied" : "Enabled Mods"}</h1>
			<div>
				<Search icon={Filter} placeholder="Filter enabled mods" bind:value={enabledModFilter} />
			</div>
			<Button
				kind="primary"
				style={changed && !deployFinished ? "background-color: green" : ""}
				icon={Rocket}
				on:click={() => {
					if (sortMods()) {
						deployOutput = ""
						deployOutputHTML = ""
						deployFinished = false
						window.ipc.send("deploy")
					} else {
						dependencyCycleModalOpen = true
					}
				}}
			>
				Apply
			</Button>
		</div>
		<br />
		<div class="h-[90vh] overflow-y-auto">
			<SortableList
				list={enabledMods}
				key="value"
				on:sort={(event) => {
					mergeConfig({
						loadOrder: event.detail.map((a) => a.value)
					})
					forceModListsUpdate = Math.random()
					changed = true
				}}
				let:item
			>
				<div class="cursor-grab">
					<Mod
						isFrameworkMod={modIsFramework(item.value)}
						manifest={modIsFramework(item.value) ? getManifestFromModID(item.value) : undefined}
						rpkgModName={!modIsFramework(item.value) ? item.value : undefined}
						darken={!((modIsFramework(item.value) ? getManifestFromModID(item.value).name : item.value) + (modIsFramework(item.value) ? getManifestFromModID(item.value).description : ""))
							.toLowerCase()
							.includes(enabledModFilter.toLowerCase())}
					>
						{#if modIsFramework(item.value) && getManifestFromModID(item.value)?.options?.filter((a) => a.type != OptionType.conditional)?.length}
							<Button
								kind="ghost"
								icon={Settings}
								iconDescription="Adjust this mod's settings"
								on:click={() => {
									goto(`/settings?mod=${getManifestFromModID(item.value).id}`)
								}}
							/>
						{/if}
						<Button
							kind="danger"
							icon={SubtractAlt}
							on:click={() => {
								mergeConfig({
									loadOrder: getConfig().loadOrder.filter((a) => a != item.value)
								})
								changed = true
								forceModListsUpdate = Math.random()
							}}
						>
							Disable
						</Button>
					</Mod>
					<br />
				</div>
			</SortableList>
		</div>
	</div>
</div>

{#if showDropHint}
	<div class="fixed inset-0 z-50 pointer-events-none bg-black/80 flex flex-col gap-4 justify-center items-center">
		<h1 class="font-bold">Drop to install</h1>
		<p class="text-sm text-neutral-300">Supports .zip, .7z, .rar, and .rpkg mod files</p>
	</div>
{/if}

<Modal
	danger
	bind:open={deleteModModalOpen}
	modalHeading="Delete mod"
	primaryButtonText="Delete the mod"
	secondaryButtonText="Cancel"
	on:click:button--secondary={() => (deleteModModalOpen = false)}
	on:submit={() => {
		window.fs.removeSync(getModFolder(deleteModInProgress))
		mergeConfig({ knownMods: getConfig().knownMods.filter((a) => a != deleteModInProgress) })

		deleteModModalOpen = false
		window.location.reload()
	}}
	shouldSubmitOnEnter={false}
>
	<p>
		{#if deleteModInProgress}
			Are you sure you want to permanently remove the <i>{modIsFramework(deleteModInProgress) ? getManifestFromModID(deleteModInProgress).name : deleteModInProgress}</i>
			mod from the Mods folder? You cannot undo this.
		{/if}
	</p>
</Modal>

<Modal alert bind:open={dependencyCycleModalOpen} modalHeading="Dependency cycle (couldn't sort mods)" primaryButtonText="OK" shouldSubmitOnEnter={false}>
	<p>The framework couldn't sort your mods! Ask the developer of whichever mod you most recently installed to investigate this. Also, report this to Atampy26 on Hitman Forum or Discord.</p>
</Modal>

<Modal passiveModal open={frameworkDeployModalOpen} modalHeading="Applying your mods" preventCloseOnClickOutside>
	Your mods are being deployed. This may take a while - grab a coffee or something.
	<br />
	<pre
		class="mt-2 h-[10vh] overflow-y-auto whitespace-pre-wrap bg-neutral-800 p-2"
		style="font-family: 'Fira Code', 'IBM Plex Mono', 'Menlo', 'DejaVu Sans Mono', 'Bitstream Vera Sans Mono', Courier, monospace; color-scheme: dark"
		id="deployOutputElement">{@html deployOutputHTML}</pre>
	{#if deployOutput.split(/\r?\n/).some((a) => a.match(/.*WARN.*?\t/)) || deployOutput.split(/\r?\n/).some((a) => a.match(/.*ERROR.*?\t/))}
		<br />
		<div class="flex flex-row gap-2 flex-wrap max-h-[15vh] overflow-y-auto">
			{#each deployDiagnostics as line}
				<InlineNotification hideCloseButton lowContrast kind={line.includes("WARN") ? "warning" : "error"}>
					<div slot="title" class="-mt-1 text-lg">
						{line.includes("WARN") ? "Warning" : "Error"}
					</div>
					<div slot="subtitle">{line.replace(/.*WARN.*?\t/, "").replace(/.*ERROR.*?\t/, "")}</div>
				</InlineNotification>
			{/each}
		</div>
	{/if}

	{#if deployFinished}
		<br />
		<div class="flex gap-4 items-center">
			{#if deployOutput
				.split(/\r?\n/)
				.map((a) => a.trim())
				.filter((a) => a.length)
				.at(-1)
				.match(/\tDone in .*/) && !deployOutput.split(/\r?\n/).some((a) => a.match(/.*WARN.*?\t/))}
				<Button kind="primary" icon={Close} on:click={() => (frameworkDeployModalOpen = false)}>Close</Button>
				<span class="text-green-300">Deploy successful</span>
			{:else if deployOutput
				.split(/\r?\n/)
				.map((a) => a.trim())
				.filter((a) => a.length)
				.at(-1)
				.match(/\tDone in .*/) && deployOutput.split(/\r?\n/).some((a) => a.match(/.*WARN.*?\t/))}
				<Button kind="primary" icon={Close} on:click={() => (frameworkDeployModalOpen = false)}>Close</Button>
				<span class="text-yellow-300">Potential issues in deployment</span>
			{:else}
				<Button kind="primary" icon={Close} on:click={() => (frameworkDeployModalOpen = false)}>Close</Button>
				<Button
					kind="primary"
					icon={CloudUpload}
					on:click={async () => {
						const req = await fetch("http://hitman-resources.netlify.app/.netlify/functions/upload-smf-log", {
							method: "POST",
							headers: {
								"Content-Type": "application/json"
							},
							body: JSON.stringify({ content: "Config:\n" + JSON.stringify(getConfig()) + "\n\nDeploy log:\n" + deployOutput })
						})

						if (req.status == 200) {
							uploadedLogURL = await req.text()

							frameworkDeployModalOpen = false
							uploadLogModalOpen = true
						} else {
							uploadLogFailedModalOpen = true
						}
					}}
				>
					Upload mod list and log
				</Button>
				<span class="text-red-300">Deploy unsuccessful</span>
			{/if}
		</div>
	{/if}
</Modal>

<TextInputModal
	bind:this={modNameInputModal}
	bind:showingModal={modNameInputModalOpen}
	modalText="Mod name"
	modalPlaceholder="Amazing RPKG Mod"
	on:close={() => {
		modNameInputModalOpen = false

		rpkgModName = (modNameInputModal.value || "").trim()
		if (!rpkgModName) {
			modFilePath = ""
			return
		}

		if (!rpkgModName.match(/^(?!(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.[^.]*)?$)[^<>:"\/\\|?*\x00-\x1F]*[^<>:"\/\\|?*\x00-\x1F .]$/iu)) {
			window.alert("That's not a valid folder name and so cannot be used for an RPKG mod name. Please try another.")
			setTimeout(() => (modNameInputModalOpen = true), 100)
		} else {
			installRPKGMod()
		}
	}}
/>

<Modal passiveModal open={rpkgModExtractionInProgress} modalHeading="Installing {rpkgModName}" preventCloseOnClickOutside>The mod is being installed - please wait.</Modal>

<Modal passiveModal open={frameworkModExtractionInProgress} modalHeading="Installing the mod" preventCloseOnClickOutside>The mod is being installed - please wait.</Modal>

<Modal alert bind:open={invalidFrameworkZipModalOpen} modalHeading="Invalid framework ZIP" primaryButtonText="OK" shouldSubmitOnEnter={false} on:submit={() => (invalidFrameworkZipModalOpen = false)}>
	<p>The framework ZIP file contains files in the root directory. Contact the mod author.</p>
</Modal>

<Modal alert bind:open={invalidModModalOpen} modalHeading="Not a mod" primaryButtonText="OK" shouldSubmitOnEnter={false} on:submit={() => (invalidModModalOpen = false)}>
	<p>This doesn't look like a mod? Make sure you select a mod ZIP, and that the mod is either a framework mod or RPKG mod.</p>
	{#if modValidationError}
		<span class="mt-1 text-xs text-neutral-300">{modValidationError}</span>
	{/if}
</Modal>

<Modal alert bind:open={invalidFrameworkModModalOpen} modalHeading="Invalid mod" primaryButtonText="OK" shouldSubmitOnEnter={false} on:submit={() => (invalidFrameworkModModalOpen = false)}>
	<p>The mod you're trying to install is invalid. Contact the mod author.</p>
	<span class="mt-1 text-xs text-neutral-300">{modValidationError}</span>
</Modal>

<Modal
	danger
	bind:open={frameworkModScriptsWarningOpen}
	modalHeading="Mod contains scripts"
	primaryButtonText="I'm sure"
	secondaryButtonText="Cancel"
	shouldSubmitOnEnter={false}
	on:click:button--secondary={() => {
		frameworkModScriptsWarningOpen = false
		modFilePath = ""
	}}
	on:click:button--primary={() => {
		if (
			window.fs
				.readdirSync("./staging")
				.some(
					(a) =>
						json5.parse(window.fs.readFileSync(window.path.join("./staging", a, "manifest.json"), "utf8")).peacockPlugins ||
						json5.parse(window.fs.readFileSync(window.path.join("./staging", a, "manifest.json"), "utf8")).options?.some((b) => b.peacockPlugins)
				)
		) {
			frameworkModScriptsWarningOpen = false

			frameworkModPeacockPluginsWarningOpen = true
		} else {
			installStagedFrameworkMods()

			finishOrContinueModInstall()
		}
	}}
>
	<p>
		This mod contains scripts; that means it is able to execute its own (external to the framework) code and effectively has complete control over your PC whenever you apply your mods. Scripts can
		do cool things and make a lot of mods possible, but they can also do bad things like installing malware on your computer. Make sure you trust whoever developed this mod, and wherever you
		downloaded it from. Are you sure you want to add this mod?
	</p>
</Modal>

<Modal
	danger
	bind:open={frameworkModPeacockPluginsWarningOpen}
	modalHeading="Mod contains Peacock plugins"
	primaryButtonText="I'm sure"
	secondaryButtonText="Cancel"
	shouldSubmitOnEnter={false}
	on:click:button--secondary={() => {
		frameworkModPeacockPluginsWarningOpen = false
		modFilePath = ""
	}}
	on:click:button--primary={() => {
		installStagedFrameworkMods()

		finishOrContinueModInstall()
	}}
>
	<p>
		This mod contains Peacock plugins; if you use the Peacock server emulator after applying this mod, the mod's plugins will have complete control over your PC. Make sure you trust whoever
		developed this mod, and wherever you downloaded it from. Are you sure you want to add this mod?
	</p>
</Modal>

<Modal
	alert
	bind:open={displayExtractedModsDialog}
	modalHeading="Incorrectly installed mod{extractedMods.length > 1 ? 's' : ''}"
	primaryButtonText="OK"
	shouldSubmitOnEnter={false}
	on:submit={() => (displayExtractedModsDialog = false)}
>
	<p>
		The mod{extractedMods.length > 1 ? "s" : ""}
		{extractedMods.slice(0, -1).length ? extractedMods.slice(0, -1).join(", ") + " and " + extractedMods[extractedMods.length - 1] : extractedMods[0]}
		{extractedMods.length > 1 ? "were" : "was"} installed by extracting the ZIP file directly to the Mods folder. That's not how you're meant to install mods; doing things this way could pose risks
		as it bypasses the framework's checks for mod validity and safety. Instead, use the Add a Mod button to add any mods you want. This message won't be shown again for {extractedMods.length > 1
			? "these mods"
			: "this mod"}.
		<br />
		<br />
		If you're seeing this after creating a new mod yourself, you should enable developer mode in the information page - it'll improve your experience and let you use the mod authoring tools in the
		Mod Manager.
	</p>
</Modal>

<Modal alert bind:open={uploadLogFailedModalOpen} modalHeading="Couldn't upload log" primaryButtonText="OK" shouldSubmitOnEnter={false} on:submit={() => (uploadLogFailedModalOpen = false)}>
	<p>Your log couldn't be uploaded. Make sure you're connected to the Internet.</p>
</Modal>

<Modal alert bind:open={uploadLogModalOpen} modalHeading="Log uploaded" primaryButtonText="OK" shouldSubmitOnEnter={false} on:submit={() => (uploadLogModalOpen = false)}>
	<p class="mb-2">Your deploy log has been anonymously uploaded to the Internet.</p>
	<CodeSnippet code={uploadedLogURL} />
	<br />
	<div class="mb-6" />
</Modal>

<Modal passiveModal open={autoInstallDownloading} modalHeading={"Downloading the mod"} preventCloseOnClickOutside>
	<div class="mb-2">The mod is currently being downloaded - please wait.</div>
	<br />
	<ProgressBar kind="inline" value={autoInstallDownloadProgress} max={autoInstallDownloadSize} labelText="Downloading..." />
</Modal>

<Modal
	bind:open={autoInstallModalOpen}
	modalHeading="Installing {autoInstallModName}"
	primaryButtonText="OK"
	secondaryButtonText="Cancel"
	shouldSubmitOnEnter={false}
	on:click:button--secondary={() => (autoInstallModalOpen = false)}
	on:click:button--primary={() => {
		autoInstallModalOpen = false
		modFilePath = "./tempArchive"
		addMod()
	}}
>
	<p>The mod {autoInstallModName} has been downloaded via a link - would you like to install it?</p>
</Modal>

<style>
	:global(.bx--btn--ghost) {
		color: inherit;
		@apply bg-neutral-800;
	}

	:global(.bx--btn--ghost:hover, .bx--btn--ghost:active) {
		color: inherit;
	}

	/* Remove the weird spacing; it's created by the border, which can't be seen due to the dark background */
	:global(li) {
		border: inherit !important;
		transition: inherit !important;
	}

	:global(.over) {
		border-color: inherit !important;
	}

	:global(.bx--modal-close) {
		display: none;
	}

	:global(.bx--inline-notification__icon) {
		display: none;
	}

	:global(.bx--snippet.bx--snippet--single) {
		background-color: #262626;
	}
</style>
