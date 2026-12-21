'use client';

import { useState, type FormEvent } from 'react';
import { useRouter } from 'next/navigation';
import { AI_FAMILIES, AI_MODELS, resolveModelQuery } from '#lib/records/ai-models-catalog.ts';

/** Version/alias search box backed by the full llm-zoo catalog; resolves aliases like "Opus 5.5" or "Astra 6.3" across all registries. */
export function ModelQuickSearch({ prefix = '' }: { prefix?: string }) {
	const router = useRouter();
	const [value, setValue] = useState('');

	const onSubmit = (e: FormEvent) => {
		e.preventDefault();
		const raw = value
			.trim()
			.replace(/^(?:model|ai):/i, '')
			.trim();
		if (!raw) return;
		const resolved = resolveModelQuery(raw);
		const token = resolved.kind === 'substring' ? (raw.includes(' ') ? `model:"${raw}"` : `model:${raw}`) : `model:${resolved.id}`;
		const full = [prefix, token].filter(Boolean).join(' ');
		router.push(`/?q=${encodeURIComponent(full)}&sort=newest`);
	};

	return (
		<form className="models-search-bar" onSubmit={onSubmit} role="search" aria-label="Search papers by AI model version or alias">
			<input
				type="search"
				list="llm-zoo-model-options"
				value={value}
				onChange={(e) => setValue(e.target.value)}
				placeholder="Model, version, or harness"
				aria-label="Model, version, or harness"
			/>
			<datalist id="llm-zoo-model-options">
				{AI_FAMILIES.map((f) => (
					<option key={`fam-${f.id}`} value={f.label} />
				))}
				{AI_MODELS.filter((m) => m.version || m.kind === 'harness').map((m) => (
					<option key={m.id} value={m.label} />
				))}
			</datalist>
			<button type="submit">Search</button>
		</form>
	);
}
