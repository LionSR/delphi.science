import { AI_MODELS, familyInfo, modelInfo, providerInfo } from '#lib/records/ai-models-catalog.ts';
import type { ImpactLevel } from '#lib/records/model-impact.ts';

const names: Record<string, string> = { 'gpt-oss': 'GPT-OSS', 'gemini-2': 'Gemini 2' };
export const familyName = (id: string) => familyInfo(id)?.label.replace(/ family$/i, '') ?? modelInfo(id)?.label ?? names[id] ?? id;

/** The provider whose logo stands beside a row. */
export function rowProvider(id: string, level: ImpactLevel) {
	if (level === 'providers') return id;
	return (level === 'families' ? familyInfo(id)?.provider : undefined) ?? modelInfo(id)?.provider ?? 'other';
}

export function impactName(id: string, level: ImpactLevel) {
	if (level === 'providers') return providerInfo(id).name;
	if (level === 'versions' || level === 'tools') return modelInfo(id)?.label ?? id;
	const model = modelInfo(id);
	const broad =
		!familyInfo(id) &&
		model &&
		!model.version &&
		providerInfo(model.provider).short === model.label &&
		AI_MODELS.some((m) => m.provider === model.provider && m.version && m.family !== id);
	return familyName(id) + (broad ? ', model not named' : '');
}
