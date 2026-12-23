import type { Metadata } from 'next';
import { ModelsView, modelsMetadata, type ModelsSearchParams } from './models-view.tsx';

export const dynamic = 'force-dynamic';

export async function generateMetadata({ searchParams }: { searchParams: ModelsSearchParams }): Promise<Metadata> {
	return modelsMetadata(searchParams);
}

export default async function ModelsPage({ searchParams }: { searchParams: ModelsSearchParams }) {
	return <ModelsView searchParams={searchParams} basePath="/models" />;
}
