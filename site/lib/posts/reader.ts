import type { Voter } from '#lib/accounts/keys.ts';

export type Reader = string | null;
export const reader = (who: Voter | null | undefined): Reader => who?.login ?? null;
