// GitHub-Linguist-colored language, proof-assistant, and scientific tool badges.
import { codeLanguageInfo, codeToolInfo } from '#lib/records/code-languages.ts';

export function CodeLanguageBadges({
	languages,
	tools,
	maxLanguages = 2,
	maxTools = 0,
	skipLean = false,
	link = true,
}: {
	languages?: readonly string[];
	tools?: readonly string[];
	maxLanguages?: number;
	maxTools?: number;
	skipLean?: boolean;
	link?: boolean;
}) {
	const shownLangs = (languages ?? [])
		.filter((id) => !(skipLean && id === 'lean'))
		.slice(0, maxLanguages);
	const shownTools = (tools ?? []).slice(0, maxTools);
	if (!shownLangs.length && !shownTools.length) return null;

	return (
		<>
			{shownLangs.map((id) => {
				const meta = codeLanguageInfo(id);
				const label = meta?.shortLabel ?? meta?.label ?? id;
				const color = meta?.color ?? '#64748B';
				const content = (
					<>
						<span className="lang-dot" style={{ backgroundColor: color }} aria-hidden="true" />
						{label}
					</>
				);
				return link ? (
					<a
						key={`lang:${id}`}
						className="pill lang-pill"
						href={`/?q=${encodeURIComponent(`lang:${id}`)}&sort=newest`}
						title={`Filter works using ${meta?.label ?? id}`}
					>
						{content}
					</a>
				) : (
					<span key={`lang:${id}`} className="pill lang-pill">
						{content}
					</span>
				);
			})}
			{shownTools.map((id) => {
				const meta = codeToolInfo(id);
				const label = meta?.shortLabel ?? meta?.label ?? id;
				const color = meta?.color ?? '#64748B';
				const content = (
					<>
						<span className="lang-dot lang-dot-tool" style={{ backgroundColor: color }} aria-hidden="true" />
						{label}
					</>
				);
				return link ? (
					<a
						key={`tool:${id}`}
						className="pill lang-pill muted"
						href={`/?q=${encodeURIComponent(`tool:${id}`)}&sort=newest`}
						title={`Filter works using ${meta?.label ?? id}`}
					>
						{content}
					</a>
				) : (
					<span key={`tool:${id}`} className="pill lang-pill muted">
						{content}
					</span>
				);
			})}
		</>
	);
}
