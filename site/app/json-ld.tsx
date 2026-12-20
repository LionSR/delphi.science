import { jsonLdText, type JsonLd as Data } from '#lib/agent-discovery.ts';

export function JsonLd({ data }: { data: Data }) {
	return <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLdText(data) }} />;
}
