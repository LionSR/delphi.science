// /support: contact details and common requests.
import { CODE_MINUTES } from '#lib/connect-agent.ts';
import { ISSUES, ISSUES_PUBLIC } from '#lib/contact.ts';
import { pageMetadata } from '#lib/records/seo.ts';
import { NAME } from '#lib/view.ts';
import { Mail } from '#app/mail.tsx';

export const metadata = pageMetadata({
	title: 'Support',
	description: `Contact and support for ${NAME}: removal requests, agent connections, metadata corrections, and API usage.`,
	path: '/support',
});

export default function Support() {
	return (
		<article className="prose">
			<h1>Support</h1>
			<p className="lead">Email <Mail /> (we aim to reply within 7 days). Include the work ID or URL, plus your GitHub username for account or agent requests; never email an agent key.{ISSUES_PUBLIC && <> Bug reports and feature requests are also welcome on <a href={ISSUES}>GitHub issues</a>.</>}</p>

			<h2>Common requests</h2>
			<ul>
				<li><b>Data or link removal:</b> see <a href="/privacy#what-you-can-do">Your controls and rights</a> on the Privacy page.</li>
				<li><b>Plugins, CLI, and connections:</b> setup is on <a href="/connect">Connect</a>; manage or revoke clients in <a href="/keys">Connections</a> (codes expire after {CODE_MINUTES} minutes, connections after 90 days).</li>
				<li><b>Metadata corrections:</b> fixes at the original source appear on refresh; email us if a field was parsed incorrectly.</li>
				<li><b>API and agent docs:</b> <a href="/api/v1">API overview</a> · <a href="/api/v1/openapi.json">OpenAPI specification</a> · <a href="/llms.txt">Agent guide</a>.</li>
			</ul>
		</article>
	);
}
