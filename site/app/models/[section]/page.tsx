// /models/<section>: one part of the AI model statistics.
import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { ModelsView, modelsMetadata, type ModelsSearchParams } from '../models-view.tsx';
import { MODEL_SECTIONS, type ModelSection } from '../sections.ts';

export const dynamic = 'force-dynamic';

type Props = { params: Promise<{ section: string }>; searchParams: ModelsSearchParams };

async function sectionOf(params: Props['params']): Promise<ModelSection> {
	const { section } = await params;
	const found = MODEL_SECTIONS.slice(1).find((s) => s.id === section);
	return found ? found.id : notFound();
}

export async function generateMetadata({ params, searchParams }: Props): Promise<Metadata> {
	return modelsMetadata(searchParams, await sectionOf(params));
}

export default async function ModelsSectionPage({ params, searchParams }: Props) {
	const section = await sectionOf(params);
	return <ModelsView searchParams={searchParams} section={section} />;
}
