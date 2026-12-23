// Saves every card of the blog as a picture for social media, from the pages of a running site:
//   npm run dev, then: npm run blog-cards
// Writes public/blog/<slug>/<page>.png (1080 px wide) and public/blog/<slug>/share.png (1200 x 630, the link preview).
import { spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { postPages, postPath, POSTS } from '../lib/blog.ts';

const site = process.env.SITE_URL ?? 'http://localhost:3000';
const chrome = process.env.CHROME ?? '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const profile = mkdtempSync(join(tmpdir(), 'blog-cards-'));
const browser = spawn(chrome, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--hide-scrollbars', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
const closed = new Promise((resolve) => browser.once('exit', resolve));

const CARD = '[data-share] { display: none !important; } [data-page]::before { content: "delphi.science/blog  "; } nextjs-portal { display: none; } article > [id^="p"] { padding-bottom: 4.5rem; }';
const PREVIEW = `${CARD}
	main { max-width: none; padding: 0; } main > header { display: none; }
	article > header { box-sizing: border-box; width: 1200px; height: 630px; padding: 48px 56px 56px !important; display: grid !important; grid-template-columns: 500px 1fr; grid-template-rows: auto auto auto 1fr; column-gap: 56px; overflow: hidden; }
	article > header > :first-child { grid-column: 1 / -1; margin-bottom: 32px; }
	article > header > h1 { grid-column: 1; font-size: 46px !important; } article > header > p { grid-column: 1; font-size: 30px !important; }
	article > header > p:nth-of-type(2) { display: none; }
	article > header > :nth-child(5) { grid-column: 2; grid-row: 2 / 5; align-self: center; margin-top: 0; max-height: 470px; }
	article > header > div:nth-child(5):has(h3) { grid-template-columns: 1fr; gap: 16px; }`;

try {
	const address = await new Promise((resolve, reject) => {
		let log = '';
		browser.stderr.on('data', (chunk) => { const found = (log += chunk).match(/ws:\/\/\S+/); if (found) resolve(found[0]); });
		browser.once('exit', () => reject(new Error(`Chrome did not start: ${log}`)));
	});
	const { host } = new URL(address);
	const [tab] = (await (await fetch(`http://${host}/json`)).json()).filter((t) => t.type === 'page');
	const socket = new WebSocket(tab.webSocketDebuggerUrl);
	await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
	const waiting = new Map();
	let id = 0;
	socket.onmessage = ({ data }) => { const m = JSON.parse(data); waiting.get(m.id)?.(m); waiting.delete(m.id); };
	const send = (method, params = {}) => new Promise((resolve, reject) => {
		waiting.set(++id, (m) => (m.error ? reject(new Error(`${method}: ${m.error.message}`)) : resolve(m.result)));
		socket.send(JSON.stringify({ id, method, params }));
	});
	const run = async (expression) => {
		const { result, exceptionDetails } = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
		if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
		return result.value;
	};
	const open = async (path, width, css) => {
		await send('Emulation.setDeviceMetricsOverride', { width, height: 900, deviceScaleFactor: width === 540 ? 2 : 1, mobile: false });
		await send('Page.navigate', { url: site + path });
		for (let tries = 0; !(await run(`location.pathname === ${JSON.stringify(path)} && document.readyState === 'complete'`)); tries++) {
			if (tries > 150) throw new Error(`${site}${path} did not load`);
			await new Promise((resolve) => setTimeout(resolve, 200));
		}
		await run(`document.head.append(Object.assign(document.createElement('style'), { textContent: ${JSON.stringify(css)} })); document.fonts.ready.then(() => true)`);
	};
	const save = async (selector, file) => {
		const clip = await run(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return { x: r.x + scrollX, y: r.y + scrollY, width: r.width, height: r.height, scale: 1 }; })()`);
		const { data } = await send('Page.captureScreenshot', { format: 'png', clip, captureBeyondViewport: true });
		writeFileSync(file, Buffer.from(data, 'base64'));
	};
	for (const post of POSTS) {
		const folder = join(import.meta.dirname, '../public/blog', post.slug);
		rmSync(folder, { recursive: true, force: true });
		mkdirSync(folder, { recursive: true });
		const [first, last] = postPages(post);
		await open(postPath(post), 540, CARD);
		for (let page = first; page <= last; page++) await save(`#p${page}`, join(folder, `${page}.png`));
		await open(postPath(post), 1200, PREVIEW);
		await save(`#p${first}`, join(folder, 'share.png'));
		console.log(`${post.slug}: pages ${first}–${last}`);
	}
	socket.close();
} finally {
	browser.kill();
	await closed;
	rmSync(profile, { recursive: true, force: true });
}
