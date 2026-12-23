import type { Metadata } from 'next';
import { AuthorsView, authorsMetadata, type AuthorsSearchParams } from '#app/authors/authors-view.tsx';

export const dynamic = 'force-dynamic';

export async function generateMetadata({ searchParams }: { searchParams: AuthorsSearchParams }): Promise<Metadata> {
	return authorsMetadata(searchParams);
}

export default async function StatsAuthors({ searchParams }: { searchParams: AuthorsSearchParams }) {
	return <AuthorsView searchParams={searchParams} basePath="/stats/authors" />;
}
