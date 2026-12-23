'use client';
// Sharing an issue or one of its cards. On a phone both open the system's share sheet.
import { useState } from 'react';
import styles from './blog.module.css';

/** Shares the picture of one card, or saves it where files cannot be shared. */
export function ShareCard({ image, page }: { image: string; page: number }) {
	return (
		<a href={image} download={`delphi-blog-${page}.png`} className={styles.save} data-share aria-label={`Share page ${page} as a picture`} onClick={async (e) => {
			if (!matchMedia('(pointer: coarse)').matches || !navigator.canShare) return;
			e.preventDefault();
			const file = new File([await (await fetch(image)).blob()], `delphi-blog-${page}.png`, { type: 'image/png' });
			if (navigator.canShare({ files: [file] })) await navigator.share({ files: [file] }).catch(() => {});
			else location.href = image;
		}}>Save picture</a>
	);
}

// Logos from Simple Icons (CC0).
const X = 'M18.901 1.153h3.68l-8.04 9.19L24 22.846h-7.406l-5.8-7.584-6.638 7.584H.474l8.6-9.83L0 1.154h7.594l5.243 6.932ZM17.61 20.644h2.039L6.486 3.24H4.298Z';
const BLUESKY = 'M12 10.8c-1.087-2.114-4.046-6.053-6.798-7.995C2.566.944 1.561 1.266.902 1.565.139 1.908 0 3.08 0 3.768c0 .69.378 5.65.624 6.479.815 2.736 3.713 3.66 6.383 3.364.136-.02.275-.039.415-.056-.138.022-.276.04-.415.056-3.912.58-7.387 2.005-2.83 7.078 5.013 5.19 6.87-1.113 7.823-4.308.953 3.195 2.05 9.271 7.733 4.308 4.267-4.308 1.172-6.498-2.74-7.078a8.741 8.741 0 0 1-.415-.056c.14.017.279.036.415.056 2.67.297 5.568-.628 6.383-3.364.246-.828.624-5.79.624-6.478 0-.69-.139-1.861-.902-2.206-.659-.298-1.664-.62-4.3 1.24C16.046 4.748 13.087 8.687 12 10.8Z';
const LINKEDIN = 'M20.447 20.452h-3.554v-5.569c0-1.328-.027-3.037-1.852-3.037-1.853 0-2.136 1.445-2.136 2.939v5.667H9.351V9h3.414v1.561h.046c.477-.9 1.637-1.85 3.37-1.85 3.601 0 4.267 2.37 4.267 5.455v6.286zM5.337 7.433c-1.144 0-2.063-.926-2.063-2.065 0-1.138.92-2.063 2.063-2.063 1.14 0 2.064.925 2.064 2.063 0 1.139-.925 2.065-2.064 2.065zm1.782 13.019H3.555V9h3.564v11.452zM22.225 0H1.771C.792 0 0 .774 0 1.729v20.542C0 23.227.792 24 1.771 24h20.451C23.2 24 24 23.227 24 22.271V1.729C24 .774 23.2 0 22.222 0h.003z';
const WEIBO = 'M10.098 20.323c-3.977.391-7.414-1.406-7.672-4.02-.259-2.609 2.759-5.047 6.74-5.441 3.979-.394 7.413 1.404 7.671 4.018.259 2.6-2.759 5.049-6.737 5.439l-.002.004zM9.05 17.219c-.384.616-1.208.884-1.829.602-.612-.279-.793-.991-.406-1.593.379-.595 1.176-.861 1.793-.601.622.263.82.972.442 1.592zm1.27-1.627c-.141.237-.449.353-.689.253-.236-.09-.313-.361-.177-.586.138-.227.436-.346.672-.24.239.09.315.36.18.601l.014-.028zm.176-2.719c-1.893-.493-4.033.45-4.857 2.118-.836 1.704-.026 3.591 1.886 4.21 1.983.64 4.318-.341 5.132-2.179.8-1.793-.201-3.642-2.161-4.149zm7.563-1.224c-.346-.105-.57-.18-.405-.615.375-.977.42-1.804 0-2.404-.781-1.112-2.915-1.053-5.364-.03 0 0-.766.331-.571-.271.376-1.217.315-2.224-.27-2.809-1.338-1.337-4.869.045-7.888 3.08C1.309 10.87 0 13.273 0 15.348c0 3.981 5.099 6.395 10.086 6.395 6.536 0 10.888-3.801 10.888-6.82 0-1.822-1.547-2.854-2.915-3.284v.01zm1.908-5.092c-.766-.856-1.908-1.187-2.96-.962-.436.09-.706.511-.616.932.09.42.511.691.932.602.511-.105 1.067.044 1.442.465.376.421.466.977.316 1.473-.136.406.089.856.51.992.405.119.857-.105.992-.512.33-1.021.12-2.178-.646-3.035l.03.045zm2.418-2.195c-1.576-1.757-3.905-2.419-6.054-1.968-.496.104-.812.587-.706 1.081.104.496.586.813 1.082.707 1.532-.331 3.185.15 4.296 1.383 1.112 1.246 1.429 2.943.947 4.416-.165.48.106 1.007.586 1.157.479.165.991-.104 1.157-.586.675-2.088.241-4.478-1.338-6.235l.03.045z';
const LINK = 'M10.6 13.4a1 1 0 0 1 0-1.4l3-3a1 1 0 0 1 1.4 1.4l-3 3a1 1 0 0 1-1.4 0zM8 21a5 5 0 0 1-3.5-8.5l3-3L9 11l-3 3a3 3 0 0 0 4 4l3-3 1.500 1.500-3 3A5 5 0 0 1 8 21zm8.500-6.500L15 13l3-3a3 3 0 0 0-4-4l-3 3-1.500-1.500 3-3a5 5 0 0 1 7 7z';
const DONE = 'M9 16.200 4.800 12l-1.400 1.400L9 19 21 7l-1.400-1.400z';
const Icon = ({ path }: { path: string }) => <svg viewBox="0 0 24 24" aria-hidden="true"><path d={path} /></svg>;

export function ShareIssue({ url, text }: { url: string; text: string }) {
	const [copied, setCopied] = useState(false);
	const q = encodeURIComponent;
	const sites = [
		['X', X, `https://x.com/intent/post?text=${q(text)}&url=${q(url)}`],
		['Bluesky', BLUESKY, `https://bsky.app/intent/compose?text=${q(`${text} ${url}`)}`],
		['LinkedIn', LINKEDIN, `https://www.linkedin.com/sharing/share-offsite/?url=${q(url)}`],
		['Weibo', WEIBO, `https://service.weibo.com/share/share.php?title=${q(text)}&url=${q(url)}`],
	];
	return (
		<div className={styles.share} data-share>
			{sites.map(([name, path, href]) => <a key={name} href={href} target="_blank" rel="noopener" aria-label={`Share on ${name}`} title={`Share on ${name}`}><Icon path={path} /></a>)}
			<button type="button" aria-label={copied ? 'Link copied' : 'Copy link'} title={copied ? 'Link copied' : 'Copy link'} onClick={async () => { await navigator.clipboard.writeText(url); setCopied(true); setTimeout(() => setCopied(false), 2000); }}><Icon path={copied ? DONE : LINK} /></button>
		</div>
	);
}
