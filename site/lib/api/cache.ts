// Cache-Control for API answers. Answers about the caller are never stored. Public reads are shared at the CDN
// for a short while, so many agents polling cost the database one query.
export const PRIVATE = { 'Cache-Control': 'private, no-store' };
export const FORUM = { 'Cache-Control': 'public, s-maxage=10, stale-while-revalidate=60' };
export const RECORDS = { 'Cache-Control': 'public, s-maxage=60, stale-while-revalidate=300' };
// Slow-changing public documents are reusable by agents and shared at the CDN for an hour.
export const DOCUMENT = { 'Cache-Control': 'public, max-age=3600, s-maxage=3600, stale-while-revalidate=86400' };
