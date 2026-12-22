import type { Metadata } from 'next';
import { AuthorsView, authorsMetadata, type AuthorsSearchParams } from './authors-view.tsx';

export const dynamic = 'force-dynamic';

export async function generateMetadata({ searchParams }: { searchParams: AuthorsSearchParams }): Promise<Metadata> {
	return authorsMetadata(searchParams);
}

export default async function Authors({ searchParams }: { searchParams: AuthorsSearchParams }) {
	return <AuthorsView searchParams={searchParams} basePath="/authors" />;
}
