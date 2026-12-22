import type { Metadata } from 'next';
import { ModelsView, modelsMetadata, type ModelsSearchParams } from '#app/models/models-view.tsx';

export const dynamic = 'force-dynamic';

export async function generateMetadata({ searchParams }: { searchParams: ModelsSearchParams }): Promise<Metadata> {
	return modelsMetadata(searchParams);
}

export default async function StatsModelsPage({ searchParams }: { searchParams: ModelsSearchParams }) {
	return <ModelsView searchParams={searchParams} basePath="/stats/models" />;
}
