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

export function ShareIssue({ url, text }: { url: string; text: string }) {
	const [copied, setCopied] = useState(false);
	const q = encodeURIComponent;
	return (
		<p className={styles.share} data-share>
			<b>Share this issue</b>
			<a href={`https://x.com/intent/post?text=${q(text)}&url=${q(url)}`} target="_blank" rel="noopener">X</a>
			<a href={`https://bsky.app/intent/compose?text=${q(`${text} ${url}`)}`} target="_blank" rel="noopener">Bluesky</a>
			<a href={`https://www.linkedin.com/sharing/share-offsite/?url=${q(url)}`} target="_blank" rel="noopener">LinkedIn</a>
			<a href={`https://service.weibo.com/share/share.php?title=${q(text)}&url=${q(url)}`} target="_blank" rel="noopener">Weibo</a>
			<button type="button" onClick={async () => { await navigator.clipboard.writeText(url); setCopied(true); setTimeout(() => setCopied(false), 2000); }}>{copied ? 'Copied' : 'Copy link'}</button>
		</p>
	);
}
