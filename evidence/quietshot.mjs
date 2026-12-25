// Renders the session link preview and the bot session list with one quiet worker, before and after the label fix.
import { spawn } from "node:child_process";
import { copyFileSync } from "node:fs";
import { createRequire } from "node:module";
import { homedir } from "node:os";
import { join } from "node:path";
const E = join(homedir(), ".ao/dev/ao179-evidence");
const tree = join(E, "ui/m12180/frontend"), fixed = join(E, "wt-12180/frontend");
const { chromium } = createRequire(join(tree, "package.json"))("playwright-core");
const env = { ...process.env, VITE_AO_API_BASE_URL: "http://127.0.0.1:4420" };
const vite = spawn(process.execPath, ["node_modules/vite/bin/vite.js", "--config", "vite.lab.config.ts", "--host", "127.0.0.1", "--port", "6420", "--strictPort"], { cwd: tree, env, stdio: ["ignore", "ignore", "inherit"] });
let browser;
try {
	const url = "http://127.0.0.1:6420/lab-quiet.html";
	for (let i = 0; i < 90; i++) { try { if ((await fetch(url)).ok) break; } catch {} await new Promise((r) => setTimeout(r, 500)); }
	browser = await chromium.launch({ channel: "chrome", headless: true });
	const shoot = async (name) => {
		const page = await browser.newPage({ viewport: { width: 860, height: 260 }, deviceScaleFactor: 2, colorScheme: "dark" });
		const errors = [];
		page.on("pageerror", (e) => errors.push(e.message.slice(0, 300)));
		await page.goto(url);
		await page.getByText("Long command").waitFor({ timeout: 60000 }).catch((e) => errors.push(e.message.slice(0, 200)));
		await page.waitForTimeout(1200);
		await page.screenshot({ path: join(E, "shots", `quiet-label-${name}.png`) });
		console.log(name, JSON.stringify((await page.locator("body").innerText()).replace(/\s+/g, " ")), JSON.stringify(errors.slice(0, 4)));
		await page.close();
	};
	await shoot("before");
	for (const f of ["components/SessionLinkPreviewCard.tsx", "components/bots/BotSessionList.tsx"]) copyFileSync(join(fixed, "src/renderer", f), join(tree, "src/renderer", f));
	await new Promise((r) => setTimeout(r, 1000));
	await shoot("after");
} finally {
	await browser?.close();
	vite.kill("SIGTERM");
	setTimeout(() => process.exit(0), 300);
}
