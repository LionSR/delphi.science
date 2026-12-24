'use client';
// Copies the text of the element just before it, so the text never crosses into the client bundle.
import { useEffect, useState } from 'react';

/** `text` is what the button shows; `label` names it for a screen reader. */
export function CopyButton({ label = 'Copy', text = 'Copy', className }: { label?: string; text?: string; className?: string }) {
	const [copied, setCopied] = useState(false);
	useEffect(() => {
		if (!copied) return;
		const t = setTimeout(() => setCopied(false), 2000);
		return () => clearTimeout(t);
	}, [copied]);
	return <button type="button" className={className} aria-label={label} title={label} onClick={async (e) => {
		await navigator.clipboard.writeText(e.currentTarget.previousElementSibling?.textContent ?? '');
		setCopied(true);
	}}>{copied ? 'Copied' : text}</button>;
}
