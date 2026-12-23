// Generates site/lib/records/ai-models.json from the local llm-zoo catalog + curated research models & harnesses.
// Usage: node site/scripts/sync-llm-zoo.mjs [path/to/llm-zoo/dist/index.cjs]
import { writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const zooPath = process.argv[2] ?? '/Users/siruilu/Local/my-texra-ai/llm-zoo/dist/index.cjs';
const zoo = require(zooPath);

const PROVIDERS = [
	{ id: 'openai', name: 'OpenAI', short: 'OpenAI', colorLight: '#0d8a6a', colorDark: '#34d399', aliases: ['openai', 'chatgpt', 'gpt', 'codex', 'o1', 'o3', 'o4'] },
	{ id: 'anthropic', name: 'Anthropic', short: 'Claude', colorLight: '#b85332', colorDark: '#ec9274', aliases: ['anthropic', 'claude', 'opus', 'sonnet', 'haiku', 'fable', 'mythos'] },
	{ id: 'google', name: 'Google', short: 'Gemini', colorLight: '#1a62cc', colorDark: '#7ab3ff', aliases: ['google', 'gemini', 'deepmind', 'antigravity', 'cogentic', 'alphaproof', 'alphaevolve'] },
	{ id: 'deepseek', name: 'DeepSeek', short: 'DeepSeek', colorLight: '#3451c7', colorDark: '#819dff', aliases: ['deepseek'] },
	{ id: 'xai', name: 'xAI', short: 'Grok', colorLight: '#1f2430', colorDark: '#e4e8f2', aliases: ['xai', 'grok'] },
	{ id: 'moonshot', name: 'Moonshot', short: 'Kimi', colorLight: '#0d6e68', colorDark: '#3dd8c8', aliases: ['moonshot', 'kimi'] },
	{ id: 'alibaba', name: 'Alibaba', short: 'Qwen', colorLight: '#7431d9', colorDark: '#c490ff', aliases: ['alibaba', 'dashscope', 'qwen', 'qwq'] },
	{ id: 'glm', name: 'Zhipu', short: 'GLM', colorLight: '#2563eb', colorDark: '#60a5fa', aliases: ['glm', 'zhipu', 'z.ai', 'chatglm'] },
	{ id: 'minimax', name: 'MiniMax', short: 'MiniMax', colorLight: '#be185d', colorDark: '#f472b6', aliases: ['minimax'] },
	{ id: 'meta', name: 'Meta', short: 'Meta', colorLight: '#0b5ed7', colorDark: '#6ba8ff', aliases: ['meta', 'llama', 'muse'] },
	{ id: 'harmonic', name: 'Harmonic', short: 'Aristotle', colorLight: '#6138e0', colorDark: '#b39bff', aliases: ['harmonic', 'aristotle'] },
	{ id: 'mistral', name: 'Mistral', short: 'Mistral', colorLight: '#b45309', colorDark: '#f6b73c', aliases: ['mistral', 'mixtral', 'codestral'] },
	{ id: 'axiom', name: 'Axiom', short: 'Axiom', colorLight: '#0369a1', colorDark: '#4ec3f7', aliases: ['axiom', 'axiomprover'] },
	{ id: 'other', name: 'Other AI', short: 'Other AI', colorLight: '#52596b', colorDark: '#9aa4b8', aliases: ['other', 'copilot', 'cursor', 'perplexity', 'doubao', 'poe', 'bolzano', 'aleph'] },
];

const PROVIDER_MAP = {
	openai: 'openai',
	anthropic: 'anthropic',
	google: 'google',
	deepseek: 'deepseek',
	xai: 'xai',
	moonshot: 'moonshot',
	dashscope: 'alibaba',
	glm: 'glm',
	minimax: 'minimax',
	meta: 'meta',
	copilot: 'other',
};

const normSlug = (s) => s.toLowerCase().replace(/[^a-z0-9.]+/g, '-').replace(/^-|-$/g, '');
const cleanAlias = (s) => s.trim().toLowerCase().replace(/\s+/g, ' ');

/** Canonicalizes a raw llm-zoo model id into a clean versioned slug (merging dated snapshots). */
function canonicalId(provider, rawId) {
	let id = rawId.toLowerCase();
	// Strip provider prefix from openrouter-style ids (others/meta-llama/...)
	if (id.includes('/')) id = id.split('/').pop();
	// Strip snapshot date suffixes like -20250514, -2026-03-05, -0709, -1212, -0309, -0905, -09-2025
	id = id
		.replace(/-\d{4}-\d{2}-\d{2}$/, '')
		.replace(/-\d{8}$/, '')
		.replace(/-\d{2}-\d{4}$/, '')
		.replace(/-preview$/, '')
		.replace(/-beta$/, '')
		.replace(/-latest$/, '')
		.replace(/-\d{4}(?=-|$)/g, '');
	// Normalize Claude dashed minor versions (claude-opus-5-5 -> claude-opus-5.5, claude-3-5-sonnet -> claude-3.5-sonnet)
	if (provider === 'anthropic') {
		id = id.replace(/(\d)-(\d)(?=-|$)/g, '$1.$2');
	}
	return id.replace(/--+/g, '-').replace(/-$/, '');
}

function inferFamilyAndVersion(provider, id, label) {
	// OpenAI
	if (provider === 'openai') {
		if (/^gpt-6\b|^gpt-6\./.test(id)) {
			const m = id.match(/^gpt-(6(?:\.\d+)?(?:-[a-z]+)?)/);
			return { family: 'gpt-6', version: m ? m[1] : '6' };
		}
		if (/^gpt-5\b|^gpt-5\./.test(id)) {
			const m = id.match(/^gpt-(5(?:\.\d+)?(?:-[a-z]+)?)/);
			return { family: 'gpt-5', version: m ? m[1] : '5' };
		}
		if (/^gpt-4/.test(id)) return { family: 'gpt-4', version: id.replace(/^gpt-/, '') };
		if (/^gpt-oss/.test(id)) return { family: 'gpt-oss', version: id.replace(/^gpt-oss-?/, '') };
		if (/^o[134]\b|^o[134]-/.test(id)) return { family: id.slice(0, 2), version: id };
	}
	// Anthropic
	if (provider === 'anthropic') {
		const tier = id.match(/\b(opus|sonnet|haiku|fable|mythos)\b/)?.[1];
		const ver = id.match(/\b(\d+(?:\.\d+)?)\b/)?.[1] ?? '';
		if (tier) return { family: `claude-${tier}`, version: ver };
		return { family: 'claude', version: ver };
	}
	// Google
	if (provider === 'google') {
		const m = id.match(/^gemini-(\d+(?:\.\d+)?)(?:-(.+))?$/);
		if (m) {
			const major = m[1].split('.')[0];
			return { family: `gemini-${major}`, version: m[2] ? `${m[1]}-${m[2]}` : m[1] };
		}
		return { family: 'gemini', version: '' };
	}
	// xAI
	if (provider === 'xai') {
		const m = id.match(/^grok-(\d+(?:\.\d+)?)/);
		if (m) return { family: `grok-${m[1].split('.')[0]}`, version: m[1] };
		return { family: 'grok', version: '' };
	}
	// DeepSeek
	if (provider === 'deepseek') {
		if (id.includes('v4')) return { family: 'deepseek-v4', version: id.replace(/^deepseek-/, '') };
		if (id.includes('v3') || id === 'deepseek-chat') return { family: 'deepseek-v3', version: 'v3' };
		if (id.includes('r1') || id === 'deepseek-reasoner') return { family: 'deepseek-r1', version: 'r1' };
		if (id.includes('flash')) return { family: 'deepseek-v4', version: 'flash' };
		return { family: 'deepseek', version: id.replace(/^deepseek-?/, '') };
	}
	// Moonshot / Kimi
	if (provider === 'moonshot') {
		const m = id.match(/^kimi-(k\d+(?:\.\d+)?)/);
		if (m) return { family: `kimi-${m[1].split('.')[0]}`, version: m[1] };
		return { family: 'kimi', version: '' };
	}
	// Alibaba / Qwen
	if (provider === 'alibaba') {
		const m = id.match(/^qwen-?(\d+(?:\.\d+)?)/);
		if (m) return { family: `qwen-${m[1].split('.')[0]}`, version: m[1] };
		if (id.startsWith('qwq')) return { family: 'qwq', version: '32b' };
		return { family: 'qwen', version: '' };
	}
	// Zhipu GLM
	if (provider === 'glm') {
		const m = id.match(/^glm-(\d+(?:\.\d+)?)/);
		if (m) return { family: `glm-${m[1].split('.')[0]}`, version: m[1] };
		return { family: 'glm', version: '' };
	}
	// MiniMax
	if (provider === 'minimax') {
		const m = id.match(/^minimax-(m\d+(?:\.\d+)?|01)/);
		if (m) return { family: `minimax-${m[1].split('.')[0]}`, version: m[1].toUpperCase() };
		return { family: 'minimax', version: '' };
	}
	// Meta
	if (provider === 'meta') {
		const m = id.match(/^muse-(spark|ember|wonder)-(\d+(?:\.\d+)?)/);
		if (m) return { family: `muse-${m[1]}`, version: m[2] };
		const lm = id.match(/^llama-(\d+(?:\.\d+)?)/);
		if (lm) return { family: `llama-${lm[1].split('.')[0]}`, version: lm[1] };
		return { family: 'meta', version: '' };
	}
	return { family: normSlug(label), version: '' };
}

function makeLabels(provider, id, rawLabel) {
	// Ensure display label is clean and unambiguous (e.g. "Claude Opus 5.5", shortLabel "Opus 5.5")
	let label = (rawLabel || id).replace(/\s*\([^)]*\)\s*/g, ' ').replace(/\s+/g, ' ').trim();
	let shortLabel = label;

	if (provider === 'anthropic') {
		// llm-zoo labels are e.g. "Opus 5.5", "Fable 5.2", "Claude 3.5 Sonnet"
		if (!/^claude\b/i.test(label)) {
			shortLabel = label;
			label = `Claude ${label}`;
		} else {
			shortLabel = label.replace(/^Claude\s+/i, '');
		}
	} else if (provider === 'openai') {
		shortLabel = label.replace(/^GPT[- ]/i, '').trim();
	} else if (provider === 'google') {
		label = label.replace(/\s+Preview$/i, '').trim();
		shortLabel = label.replace(/^Gemini\s+/i, '');
	} else if (provider === 'xai') {
		label = label.replace(/\s+Beta$/i, '').trim();
		shortLabel = label.replace(/^Grok\s+/i, '');
	} else if (provider === 'deepseek') {
		if (id === 'deepseek-r1' || id === 'deepseek-reasoner') { label = 'DeepSeek-R1'; shortLabel = 'R1'; }
		else if (id === 'deepseek-v3' || id === 'deepseek-chat') { label = 'DeepSeek-V3'; shortLabel = 'V3'; }
		else if (id === 'deepseek-flash') { label = 'DeepSeek Flash'; shortLabel = 'Flash'; }
		else shortLabel = label.replace(/^DeepSeek[- ]?/i, '');
	} else if (provider === 'moonshot') {
		shortLabel = label.replace(/^Kimi\s+/i, '');
	} else if (provider === 'alibaba') {
		shortLabel = label.replace(/^Qwen\s*/i, '');
	} else if (provider === 'glm') {
		shortLabel = label.replace(/^GLM[- ]?/i, '');
	} else if (provider === 'minimax') {
		shortLabel = label.replace(/^MiniMax[- ]?/i, '');
	} else if (provider === 'meta') {
		shortLabel = label.replace(/^Meta\s+/i, '');
	}
	return { label, shortLabel: shortLabel || label };
}

function generateAliases(provider, id, label, shortLabel, cfg) {
	const set = new Set();
	const add = (s) => {
		if (!s) return;
		const c = cleanAlias(s);
		if (c.length >= 2) set.add(c);
	};
	add(id);
	add(id.replaceAll('-', ' '));
	add(id.replaceAll('.', '-'));
	add(label);
	add(label.replaceAll('-', ' '));
	if (cfg) {
		add(cfg.id);
		add(cfg.ref);
		add(cfg.shortName);
		add(cfg.label);
		if (cfg.openrouterFullName) add(cfg.openrouterFullName);
		if (cfg.vscodeLMFullName) add(cfg.vscodeLMFullName);
	}

	// Natural human naming variations per provider!
	if (provider === 'openai') {
		// GPT-6.3 Astra <-> GPT 6.3 Astra, ChatGPT 6.3 Astra, ChatGPT-6.3 Astra, GPT Astra 6.3, Astra 6.3
		const m = id.match(/^gpt-(\d+(?:\.\d+)?)-([a-z]+)$/);
		if (m) {
			const [, ver, code] = m;
			add(`gpt-${ver}-${code}`);
			add(`gpt ${ver} ${code}`);
			add(`gpt-${ver} ${code}`);
			add(`chatgpt-${ver}-${code}`);
			add(`chatgpt ${ver} ${code}`);
			add(`chatgpt-${ver} ${code}`);
			add(`chatgpt ${code} ${ver}`);
			add(`gpt ${code} ${ver}`);
			add(`gpt-${code} ${ver}`);
			add(`${ver} ${code}`);
			add(`${code} ${ver}`);
			add(`${code}-${ver}`);
			if (ver === '6' && code === 'astra') {
				add('gpt-6');
				add('gpt 6');
				add('chatgpt 6');
				add('chatgpt-6');
				add('chatgpt 6 pro');
				add('chatgpt astra');
				add('gpt-6 pro');
				add('gpt 6 pro');
				add('gpt-astra');
				add('gpt astra');
				add('astra gpt');
			}
			if (ver === '6.3' && code === 'astra') {
				add('gpt-6.3');
				add('gpt 6.3');
				add('chatgpt 6.3');
				add('chatgpt-6.3');
			}
			if (ver === '6.2' && code === 'astra') {
				add('gpt-6.2');
				add('gpt 6.2');
				add('chatgpt 6.2');
				add('chatgpt-6.2');
			}
			if (ver === '6.1' && code === 'sol') {
				add('gpt-6.1');
				add('gpt 6.1');
				add('chatgpt 6.1');
				add('chatgpt-6.1');
			}
			if (ver === '5.6' && code === 'sol') {
				add('gpt-5.6');
				add('gpt 5.6');
				add('gpt-5.6 pro');
				add('gpt 5.6 pro');
				add('chatgpt 5.6');
				add('chatgpt-5.6');
				add('chatgpt 5.6 pro');
				add('chatgpt-5.6 pro');
			}
		}
		const mPlain = id.match(/^gpt-(\d+(?:\.\d+)?)(-pro)?$/);
		if (mPlain) {
			const [, ver, pro] = mPlain;
			add(`gpt-${ver}${pro || ''}`);
			add(`gpt ${ver}${pro ? ' pro' : ''}`);
			add(`chatgpt ${ver}${pro ? ' pro' : ''}`);
			add(`chatgpt-${ver}${pro || ''}`);
		}
	}

	if (provider === 'anthropic') {
		// Claude Opus 5.5 <-> claude-opus-5-5, claude-opus-5.5, claude 5.5 opus, opus 5.5
		const m = id.match(/^claude-(opus|sonnet|haiku|fable|mythos)-(\d+(?:\.\d+)?)$/);
		if (m) {
			const [, tier, ver] = m;
			const dashVer = ver.replace('.', '-');
			add(`claude ${tier} ${ver}`);
			add(`claude-${tier}-${ver}`);
			add(`claude-${tier}-${dashVer}`);
			add(`claude ${ver} ${tier}`);
			add(`claude-${ver}-${tier}`);
			add(`claude-${dashVer}-${tier}`);
			add(`${tier} ${ver}`);
			add(`${tier}-${ver}`);
		}
		const mOld = id.match(/^claude-(\d+(?:\.\d+)?)-(opus|sonnet|haiku)$/);
		if (mOld) {
			const [, ver, tier] = mOld;
			const dashVer = ver.replace('.', '-');
			add(`claude ${ver} ${tier}`);
			add(`claude ${tier} ${ver}`);
			add(`claude-${ver}-${tier}`);
			add(`claude-${dashVer}-${tier}`);
			add(`claude-${tier}-${ver}`);
			add(`claude-${tier}-${dashVer}`);
			add(`${tier} ${ver}`);
		}
	}

	if (provider === 'google') {
		// Gemini 4 Neon <-> Gemini Neon 4, gemini-4-neon, gemini-neon-4, gemini neon
		const m = id.match(/^gemini-(\d+(?:\.\d+)?)-([a-z]+)$/);
		if (m) {
			const [, ver, code] = m;
			add(`gemini ${ver} ${code}`);
			add(`gemini-${ver}-${code}`);
			add(`gemini ${code} ${ver}`);
			add(`gemini-${code}-${ver}`);
			if (ver === '4' && ['neon', 'carbon', 'hydrogen', 'argon'].includes(code)) {
				add(`gemini ${code}`);
				add(`gemini-${code}`);
			}
		}
	}

	if (provider === 'xai') {
		const m = id.match(/^grok-(\d+(?:\.\d+)?)$/);
		if (m) {
			add(`grok ${m[1]}`);
			add(`grok-${m[1]}`);
		}
	}

	if (provider === 'deepseek') {
		if (id === 'deepseek-r1' || id === 'deepseek-reasoner') {
			add('deepseek-r1'); add('deepseek r1'); add('deepseek-reasoner');
		}
		if (id === 'deepseek-v3' || id === 'deepseek-chat') {
			add('deepseek-v3'); add('deepseek v3'); add('deepseek-chat');
		}
	}

	if (provider === 'alibaba') {
		const m = id.match(/^qwen(\d+(?:\.\d+)?)(?:-(.+))?$/);
		if (m) {
			const [, ver, suf] = m;
			add(`qwen ${ver}${suf ? ' ' + suf.replaceAll('-', ' ') : ''}`);
			add(`qwen-${ver}${suf ? '-' + suf : ''}`);
			add(`qwen${ver}${suf ? '-' + suf : ''}`);
		}
	}

	if (provider === 'glm') {
		const m = id.match(/^glm-(\d+(?:\.\d+)?)(?:-(.+))?$/);
		if (m) {
			const [, ver, suf] = m;
			add(`glm ${ver}${suf ? ' ' + suf.replaceAll('-', ' ') : ''}`);
			add(`glm-${ver}${suf ? '-' + suf : ''}`);
			add(`glm${ver}${suf ? '-' + suf : ''}`);
		}
	}

	if (provider === 'minimax') {
		const m = id.match(/^minimax-(m\d+(?:\.\d+)?)(?:-(.+))?$/);
		if (m) {
			const [, ver, suf] = m;
			add(`minimax ${ver}${suf ? ' ' + suf.replaceAll('-', ' ') : ''}`);
			add(`minimax-${ver}${suf ? '-' + suf : ''}`);
		}
	}

	if (provider === 'moonshot') {
		const m = id.match(/^kimi-(k\d+(?:\.\d+)?)(?:-(.+))?$/);
		if (m) {
			const [, ver, suf] = m;
			add(`kimi ${ver}${suf ? ' ' + suf.replaceAll('-', ' ') : ''}`);
			add(`kimi-${ver}${suf ? '-' + suf : ''}`);
		}
	}

	return [...set].sort();
}

const byId = new Map();

// 1. Ingest all 170 models from llm-zoo
for (const cfg of Object.values(zoo.MODEL_CONFIGS)) {
	let provider = PROVIDER_MAP[cfg.provider];
	if (!provider && cfg.provider === 'others') {
		if (/llama/i.test(cfg.id)) provider = 'meta';
		else if (/qwen|qwq/i.test(cfg.id)) provider = 'alibaba';
		else provider = 'other';
	}
	if (!provider) continue;
	if (cfg.id === 'chat-latest' || cfg.id === 'gemini-flash-latest' || cfg.id === 'chatgpt-4o-latest') continue;

	let id = canonicalId(provider, cfg.id);
	if (id === 'deepseek-reasoner') id = 'deepseek-r1';
	if (id === 'deepseek-chat') id = 'deepseek-v3';
	if (id === 'llama-3.1-405b-instruct') id = 'llama-3.1';
	if (id === 'qvq-72b') id = 'qwq';
	// Skip non-reasoning duplicate of grok-4.20 into single grok-4.20
	if (id === 'grok-4.20-reasoning' || id === 'grok-4.20-non-reasoning') id = 'grok-4.20';

	const { label, shortLabel } = makeLabels(provider, id, cfg.label);
	const { family, version } = inferFamilyAndVersion(provider, id, label);
	const aliases = generateAliases(provider, id, label, shortLabel, cfg);
	const verified = cfg.source?.verified || '';

	if (byId.has(id)) {
		const prev = byId.get(id);
		prev.aliases = [...new Set([...prev.aliases, ...aliases])].sort();
		if (verified && (!prev.released || verified < prev.released)) prev.released = verified;
		if (!cfg.retired) prev.retired = false;
	} else {
		byId.set(id, {
			id,
			ref: cfg.ref,
			provider,
			family,
			version,
			label,
			shortLabel,
			kind: 'model',
			...(verified ? { released: verified } : {}),
			...(cfg.retired ? { retired: true } : {}),
			aliases,
		});
	}
}

// 2. Curated research-specific models, generic family targets, and coding/agent harnesses
const EXTRAS = [
	// OpenAI harnesses, frontier research models & generic targets
	{ id: 'gpt-ada', provider: 'openai', family: 'gpt-ada', version: 'ada', label: 'GPT-Ada', shortLabel: 'GPT-Ada', kind: 'model', released: '2026-12-21', aliases: ['gpt-ada', 'gpt ada', 'openai gpt-ada'] },
	{ id: 'chatgpt', provider: 'openai', family: 'chatgpt', version: '', label: 'ChatGPT', shortLabel: 'ChatGPT', kind: 'harness', homepage: 'https://chatgpt.com/', aliases: ['chatgpt', 'chatgpt pro', 'chatgpt plus'] },
	{ id: 'codex', provider: 'openai', family: 'codex', version: '', label: 'Codex', shortLabel: 'Codex', kind: 'harness', homepage: 'https://openai.com/codex/', aliases: ['codex', 'openai codex', 'codex cli'] },
	{ id: 'gpt-4', provider: 'openai', family: 'gpt-4', version: '4', label: 'GPT-4', shortLabel: 'GPT-4', kind: 'model', aliases: ['gpt-4', 'gpt 4'] },
	{ id: 'openai-internal', provider: 'openai', family: 'openai', version: '', label: 'OpenAI (unnamed)', shortLabel: 'OpenAI', kind: 'model', aliases: ['openai', 'openai math', 'openai model', 'openai lyra', 'lyra'] },

	// Anthropic models, harnesses & generic tier targets
	{ id: 'claude-opus-5.6', provider: 'anthropic', family: 'claude-opus', version: '5.6', label: 'Claude Opus 5.6', shortLabel: 'Opus 5.6', kind: 'model', released: '2026-12-21', aliases: ['claude opus 5.6', 'claude-opus-5.6', 'claude-opus-5-6', 'opus 5.6', 'opus-5.6'] },
	{ id: 'claude-sonnet-5.6', provider: 'anthropic', family: 'claude-sonnet', version: '5.6', label: 'Claude Sonnet 5.6', shortLabel: 'Sonnet 5.6', kind: 'model', released: '2026-12-21', aliases: ['claude sonnet 5.6', 'claude-sonnet-5.6', 'claude-sonnet-5-6', 'sonnet 5.6', 'sonnet-5.6'] },
	{ id: 'claude-code', provider: 'anthropic', family: 'claude-code', version: '', label: 'Claude Code', shortLabel: 'Claude Code', kind: 'harness', homepage: 'https://claude.com/product/claude-code', aliases: ['claude code', 'claude-code'] },
	{ id: 'claude-science', provider: 'anthropic', family: 'claude-science', version: '', label: 'Claude Science', shortLabel: 'Claude Science', kind: 'harness', homepage: 'https://www.anthropic.com/news/claude-science-ai-workbench', aliases: ['claude science', 'claude-science'] },
	{ id: 'claude-opus', provider: 'anthropic', family: 'claude-opus', version: '', label: 'Claude Opus', shortLabel: 'Opus', kind: 'model', aliases: ['claude opus', 'claude-opus'] },
	{ id: 'claude-fable', provider: 'anthropic', family: 'claude-fable', version: '', label: 'Claude Fable', shortLabel: 'Fable', kind: 'model', aliases: ['claude fable', 'claude-fable'] },
	{ id: 'claude-mythos', provider: 'anthropic', family: 'claude-mythos', version: '', label: 'Claude Mythos', shortLabel: 'Mythos', kind: 'model', aliases: ['claude mythos', 'claude-mythos'] },
	{ id: 'claude-sonnet', provider: 'anthropic', family: 'claude-sonnet', version: '', label: 'Claude Sonnet', shortLabel: 'Sonnet', kind: 'model', aliases: ['claude sonnet', 'claude-sonnet'] },
	{ id: 'claude-haiku', provider: 'anthropic', family: 'claude-haiku', version: '', label: 'Claude Haiku', shortLabel: 'Haiku', kind: 'model', aliases: ['claude haiku', 'claude-haiku'] },
	{ id: 'claude', provider: 'anthropic', family: 'claude', version: '', label: 'Claude', shortLabel: 'Claude', kind: 'model', aliases: ['claude', 'anthropic claude'] },

	// Google models & harnesses
	{ id: 'gemini-4', provider: 'google', family: 'gemini-4', version: '4', label: 'Gemini 4', shortLabel: '4', kind: 'model', aliases: ['gemini 4', 'gemini-4'] },
	{ id: 'gemini-2.5-deep-think', provider: 'google', family: 'gemini-2.5', version: '2.5-deep-think', label: 'Gemini 2.5 Deep Think', shortLabel: '2.5 Deep Think', kind: 'model', aliases: ['gemini 2.5 deep think', 'gemini deep think', 'gemini-2.5-deep-think'] },
	{ id: 'gemini', provider: 'google', family: 'gemini', version: '', label: 'Gemini', shortLabel: 'Gemini', kind: 'model', aliases: ['gemini', 'google gemini', 'google ai studio'] },
	{ id: 'antigravity', provider: 'google', family: 'antigravity', version: '', label: 'Antigravity', shortLabel: 'Antigravity', kind: 'harness', homepage: 'https://antigravity.google/', aliases: ['antigravity', 'google antigravity', 'antigravity cli'] },
	{ id: 'cogentic', provider: 'google', family: 'cogentic', version: '', label: 'Cogentic', shortLabel: 'Cogentic', kind: 'harness', homepage: 'https://research.google/blog/mathematical-proof-discovery-with-gemini/', aliases: ['cogentic'] },
	{ id: 'alphaproof', provider: 'google', family: 'alphaproof', version: '', label: 'AlphaProof', shortLabel: 'AlphaProof', kind: 'model', aliases: ['alphaproof', 'alphaproof nexus'] },
	{ id: 'alphaevolve', provider: 'google', family: 'alphaevolve', version: '', label: 'AlphaEvolve', shortLabel: 'AlphaEvolve', kind: 'harness', homepage: 'https://deepmind.google/blog/alphaevolve-a-gemini-powered-coding-agent-for-designing-advanced-algorithms/', aliases: ['alphaevolve'] },

	// DeepSeek research models
	{ id: 'deepseek-prover', provider: 'deepseek', family: 'deepseek-prover', version: '', label: 'DeepSeek-Prover', shortLabel: 'Prover', kind: 'model', aliases: ['deepseek-prover', 'deepseek prover', 'deepseek-prover-v2', 'deepseek-prover-v1.5'] },
	{ id: 'deepseek-r2', provider: 'deepseek', family: 'deepseek-r2', version: 'r2', label: 'DeepSeek-R2', shortLabel: 'R2', kind: 'model', aliases: ['deepseek-r2', 'deepseek r2'] },
	{ id: 'deepseek-v4', provider: 'deepseek', family: 'deepseek-v4', version: 'v4', label: 'DeepSeek-V4', shortLabel: 'V4', kind: 'model', aliases: ['deepseek-v4', 'deepseek v4'] },
	{ id: 'deepseek', provider: 'deepseek', family: 'deepseek', version: '', label: 'DeepSeek', shortLabel: 'DeepSeek', kind: 'model', aliases: ['deepseek'] },

	// xAI generic
	{ id: 'grok', provider: 'xai', family: 'grok', version: '', label: 'Grok', shortLabel: 'Grok', kind: 'model', aliases: ['grok', 'grok bot', 'grok-bot'] },

	// Harmonic / Axiom / Mistral / Meta / Alibaba / Moonshot / Zhipu / MiniMax generic & research additions
	{ id: 'aristotle', provider: 'harmonic', family: 'aristotle', version: '', label: 'Aristotle', shortLabel: 'Aristotle', kind: 'model', aliases: ['aristotle', 'harmonic aristotle', 'harmonic'] },
	{ id: 'axiomprover', provider: 'axiom', family: 'axiomprover', version: '', label: 'AxiomProver', shortLabel: 'AxiomProver', kind: 'model', aliases: ['axiomprover', 'axiom math', 'axiom prover'] },
	{ id: 'llama-4', provider: 'meta', family: 'llama-4', version: '4', label: 'Llama 4', shortLabel: 'Llama 4', kind: 'model', aliases: ['llama 4', 'llama-4', 'llama 4 maverick', 'llama 4 scout'] },
	{ id: 'llama-3', provider: 'meta', family: 'llama-3', version: '3', label: 'Llama 3', shortLabel: 'Llama 3', kind: 'model', aliases: ['llama 3', 'llama-3', 'llama 3.3', 'llama-3.3', 'llama 3.2', 'llama-3.2'] },
	{ id: 'muse-spark', provider: 'meta', family: 'muse-spark', version: '', label: 'Muse Spark', shortLabel: 'Muse Spark', kind: 'model', aliases: ['muse spark', 'muse-spark'] },
	{ id: 'mistral', provider: 'mistral', family: 'mistral', version: '', label: 'Mistral', shortLabel: 'Mistral', kind: 'model', aliases: ['mistral', 'mistral ai', 'mistral large', 'le chat'] },
	{ id: 'mixtral', provider: 'mistral', family: 'mixtral', version: '', label: 'Mixtral', shortLabel: 'Mixtral', kind: 'model', aliases: ['mixtral'] },
	{ id: 'codestral', provider: 'mistral', family: 'codestral', version: '', label: 'Codestral', shortLabel: 'Codestral', kind: 'model', aliases: ['codestral'] },
	{ id: 'kimi', provider: 'moonshot', family: 'kimi', version: '', label: 'Kimi', shortLabel: 'Kimi', kind: 'model', aliases: ['kimi', 'moonshot kimi'] },
	{ id: 'qwen', provider: 'alibaba', family: 'qwen', version: '', label: 'Qwen', shortLabel: 'Qwen', kind: 'model', aliases: ['qwen', 'qwen 2.5', 'qwen2.5', 'qwen 3', 'qwen3', 'qwen 3.8', 'qwen3.8', 'qwen 4', 'qwen4'] },
	{ id: 'glm', provider: 'glm', family: 'glm', version: '', label: 'GLM', shortLabel: 'GLM', kind: 'model', aliases: ['glm', 'chatglm', 'zhipu glm'] },
	{ id: 'minimax', provider: 'minimax', family: 'minimax', version: '', label: 'MiniMax', shortLabel: 'MiniMax', kind: 'model', aliases: ['minimax'] },

	// Third-party coding & math harnesses
	{ id: 'texra', provider: 'other', family: 'texra', version: '', label: 'TeXRA', shortLabel: 'TeXRA', kind: 'harness', homepage: 'https://texra.ai/', aliases: ['texra', 'texra.ai'] },
	{ id: 'cursor', provider: 'other', family: 'cursor', version: '', label: 'Cursor', shortLabel: 'Cursor', kind: 'harness', homepage: 'https://cursor.com/', aliases: ['cursor', 'cursor ide', 'cursor ai'] },
	{ id: 'github-copilot', provider: 'other', family: 'github-copilot', version: '', label: 'GitHub Copilot', shortLabel: 'Copilot', kind: 'harness', homepage: 'https://github.com/features/copilot', aliases: ['github copilot', 'copilot'] },
	{ id: 'perplexity', provider: 'other', family: 'perplexity', version: '', label: 'Perplexity', shortLabel: 'Perplexity', kind: 'harness', homepage: 'https://www.perplexity.ai/', aliases: ['perplexity', 'perplexity ai'] },
	{ id: 'doubao', provider: 'other', family: 'doubao', version: '', label: 'Doubao', shortLabel: 'Doubao', kind: 'model', aliases: ['doubao'] },
	{ id: 'bolzano', provider: 'other', family: 'bolzano', version: '', label: 'Bolzano', shortLabel: 'Bolzano', kind: 'harness', homepage: 'https://bolzano.app/', aliases: ['bolzano'] },
	{ id: 'aleph', provider: 'other', family: 'aleph', version: '', label: 'Aleph', shortLabel: 'Aleph', kind: 'harness', aliases: ['aleph'] },
	{ id: 'poe', provider: 'other', family: 'poe', version: '', label: 'Poe', shortLabel: 'Poe', kind: 'harness', homepage: 'https://poe.com/', aliases: ['poe'] },
	{ id: 'autoresearch', provider: 'other', family: 'autoresearch', version: '', label: 'AutoResearch', shortLabel: 'AutoResearch', kind: 'harness', homepage: 'https://nonoking123456.github.io/autoresearch-math/', aliases: ['autoresearch', 'autoresearch 2.0'] },
	{ id: 'hermes-agent', provider: 'other', family: 'hermes-agent', version: '', label: 'Hermes Agent', shortLabel: 'Hermes', kind: 'harness', homepage: 'https://hermesagent.com/', aliases: ['hermes agent', 'hermes-proof-finder'] },
];

for (const ex of EXTRAS) {
	if (!byId.has(ex.id)) byId.set(ex.id, ex);
	else {
		const prev = byId.get(ex.id);
		prev.aliases = [...new Set([...prev.aliases, ...ex.aliases])].sort();
	}
}

// Build family lookup table for family-level search (e.g. model:gpt-6, model:claude-opus, model:gemini-4)
const FAMILIES = [
	{ id: 'gpt-6', provider: 'openai', label: 'GPT-6 family', aliases: ['gpt-6', 'gpt 6', 'gpt6', 'astra'] },
	{ id: 'gpt-5', provider: 'openai', label: 'GPT-5 family', aliases: ['gpt-5', 'gpt 5', 'gpt5'] },
	{ id: 'gpt-4', provider: 'openai', label: 'GPT-4 family', aliases: ['gpt-4', 'gpt 4', 'gpt4'] },
	{ id: 'o3', provider: 'openai', label: 'o3 family', aliases: ['o3'] },
	{ id: 'o1', provider: 'openai', label: 'o1 family', aliases: ['o1'] },
	{ id: 'o4', provider: 'openai', label: 'o4 family', aliases: ['o4'] },
	{ id: 'claude-opus', provider: 'anthropic', label: 'Claude Opus family', aliases: ['claude opus', 'claude-opus', 'opus'] },
	{ id: 'claude-fable', provider: 'anthropic', label: 'Claude Fable family', aliases: ['claude fable', 'claude-fable', 'fable'] },
	{ id: 'claude-mythos', provider: 'anthropic', label: 'Claude Mythos family', aliases: ['claude mythos', 'claude-mythos', 'mythos'] },
	{ id: 'claude-sonnet', provider: 'anthropic', label: 'Claude Sonnet family', aliases: ['claude sonnet', 'claude-sonnet', 'sonnet'] },
	{ id: 'claude-haiku', provider: 'anthropic', label: 'Claude Haiku family', aliases: ['claude haiku', 'claude-haiku', 'haiku'] },
	{ id: 'gemini-4', provider: 'google', label: 'Gemini 4 family', aliases: ['gemini 4', 'gemini-4'] },
	{ id: 'gemini-3', provider: 'google', label: 'Gemini 3 family', aliases: ['gemini 3', 'gemini-3'] },
	{ id: 'gemini-2.5', provider: 'google', label: 'Gemini 2.5 family', aliases: ['gemini 2.5', 'gemini-2.5'] },
	{ id: 'grok-4', provider: 'xai', label: 'Grok 4 family', aliases: ['grok 4', 'grok-4'] },
	{ id: 'grok-3', provider: 'xai', label: 'Grok 3 family', aliases: ['grok 3', 'grok-3'] },
	{ id: 'deepseek-v4', provider: 'deepseek', label: 'DeepSeek V4 family', aliases: ['deepseek-v4', 'deepseek v4'] },
	{ id: 'deepseek-r1', provider: 'deepseek', label: 'DeepSeek R1 family', aliases: ['deepseek-r1', 'deepseek r1'] },
	{ id: 'kimi-k3', provider: 'moonshot', label: 'Kimi K3 family', aliases: ['kimi k3', 'kimi-k3'] },
	{ id: 'kimi-k2', provider: 'moonshot', label: 'Kimi K2 family', aliases: ['kimi k2', 'kimi-k2'] },
	{ id: 'qwen-4', provider: 'alibaba', label: 'Qwen 4 family', aliases: ['qwen 4', 'qwen-4', 'qwen4'] },
	{ id: 'qwen-3', provider: 'alibaba', label: 'Qwen 3 family', aliases: ['qwen 3', 'qwen-3', 'qwen3'] },
	{ id: 'glm-5', provider: 'glm', label: 'GLM-5 family', aliases: ['glm-5', 'glm 5', 'glm5'] },
	{ id: 'glm-4', provider: 'glm', label: 'GLM-4 family', aliases: ['glm-4', 'glm 4', 'glm4'] },
	{ id: 'muse-spark', provider: 'meta', label: 'Muse Spark family', aliases: ['muse spark', 'muse-spark'] },
	{ id: 'muse-ember', provider: 'meta', label: 'Muse Ember family', aliases: ['muse ember', 'muse-ember'] },
	{ id: 'minimax-m4', provider: 'minimax', label: 'MiniMax M4 family', aliases: ['minimax m4', 'minimax-m4'] },
	{ id: 'minimax-m3', provider: 'minimax', label: 'MiniMax M3 family', aliases: ['minimax m3', 'minimax-m3'] },
	{ id: 'minimax-m2', provider: 'minimax', label: 'MiniMax M2 family', aliases: ['minimax m2', 'minimax-m2'] },
];

const providerRank = new Map(PROVIDERS.map((p, i) => [p.id, i]));
const models = [...byId.values()].sort(
	(a, b) => (providerRank.get(a.provider) ?? 99) - (providerRank.get(b.provider) ?? 99)
		|| (a.kind === b.kind ? 0 : a.kind === 'model' ? -1 : 1)
		|| b.version.localeCompare(a.version, undefined, { numeric: true })
		|| a.id.localeCompare(b.id),
);

// Non-AI software, CAS, theorem provers, compilers, and libraries excluded from AI model tagging (shared by Python & TypeScript).
const NON_AI_TOOL_PATTERN =
	'^(?:python(?:\\s*3(?:\\.\\d+)?)?|cpython|sympy|numpy|scipy|pandas|matplotlib|' +
	'sagemath|sage|mathematica|magma|maple|matlab|pari/?gp|gap|macaulay2|singular|normaliz|' +
	'flint|arb|python-flint|mpmath|gmp|gmpy2|cadical|kissat|pysat|drat-trim|lrat-check|' +
	'z3(?:\\s+smt\\s+solver)?|nauty|bliss|highs|gfan|walnut|oscar\\.jl|rust|c\\+\\+|c|g\\+\\+|gcc|' +
	'clang|apple\\s+clang|zig|julia|node\\.js|lean(?:\\s*4)?|mathlib4?|lake|nanoda(?:_bin)?|' +
	'con-ron|lean4export|comparator|palomar\\s+comparator|hol\\s+light|isabelle|agda|coq|rocq|' +
	'mace4|prover9|pdflatex|xelatex|lualatex|latexmk|tex\\s+live|microsoft\\s+word|ec2|' +
	'google\\s+cloud\\s+vm|networkx|decimal|pandsysroots|pandroots|sl2reps|symtex|sage-flatsurf|' +
	'cake_lpr|primesum|programming\\s+language|exact\\s+rational.*|computational.*|' +
	'smt\\s+and\\s+horn.*|outward-rounded.*|pro|q)$';

const out = {
	generated_from: 'llm-zoo',
	nonAiToolPattern: NON_AI_TOOL_PATTERN,
	providers: PROVIDERS,
	families: FAMILIES,
	models,
};

const target = fileURLToPath(new URL('../lib/records/ai-models.json', import.meta.url));
writeFileSync(target, `${JSON.stringify(out, null, 2)}\n`, 'utf8');
console.log(`Synced ${models.length} models across ${PROVIDERS.length} providers and ${FAMILIES.length} families -> ${target}`);
