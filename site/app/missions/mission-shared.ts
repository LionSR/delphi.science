import type { MissionKind } from '#lib/records/missions.ts';

export const KIND_LABELS: Record<MissionKind, string> = {
	reproduction: 'Reproductions',
	certification: 'Certifications',
	formalization: 'Formalizations',
	benchmark: 'Benchmarks',
	research: 'Research',
};

export type MissionFilters = {
	kind?: string;
	outcome?: string;
	verification?: string;
	library?: string;
};

export type MissionHref = (next: MissionFilters, hash?: string) => string;
