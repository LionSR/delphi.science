'use client';

import { useEffect, useState, type RefObject } from 'react';

/** Rounds `v` up to a clean human-readable axis ceiling (1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8, 10 × 10^k). */
export function niceCeiling(v: number): number {
	const safe = Math.max(1, v);
	const magnitude = 10 ** Math.floor(Math.log10(safe));
	const step = [1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8, 10].find((s) => safe <= s * magnitude) ?? 10;
	return Math.ceil(step * magnitude);
}

/** Tracks an SVG element's rendered width with ResizeObserver so axis labels adapt cleanly. */
export function useSvgWidth(ref: RefObject<SVGSVGElement | null>, initial = 760): number {
	const [width, setWidth] = useState(initial);
	useEffect(() => {
		if (!ref.current) return;
		const observer = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
		observer.observe(ref.current);
		return () => observer.disconnect();
	}, [ref]);
	return width;
}
