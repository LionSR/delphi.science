import type { ReactNode } from 'react';
import { subjectPath, type SubjectNode } from '#lib/records/subjects.ts';
import { Icon, isIcon } from './glyph.tsx';

const fmt = (n: number) => n.toLocaleString('en');

/** One subject node and its children, matching arXiv's division → archive → class hierarchy. */
function SubjectBranch({
	node,
	path,
	hrefFor,
	top,
	defaultOpenTop,
	showCodes,
}: {
	node: SubjectNode;
	path: SubjectNode[];
	hrefFor: (key: string) => string;
	top?: boolean;
	defaultOpenTop?: boolean;
	showCodes?: boolean;
}) {
	const link = (
		<a href={hrefFor(node.key)} title={node.key} aria-current={path.at(-1) === node ? 'page' : undefined}>
			{top && isIcon(node.key) && <Icon name={node.key} />}
			{showCodes && !top ? <span className="subject-code">{node.key}</span> : null}
			<span>{node.name}</span>
		</a>
	);
	const n = <span className="n">{fmt(node.n)}</span>;
	if (!node.children.length) return <li className="subject">{link}{n}</li>;
	return (
		<li>
			<details open={path.includes(node) || Boolean(top && defaultOpenTop)}>
				<summary className="subject">{link}{n}</summary>
				<ul className="sidebar-list">
					{node.children.map((child) => (
						<SubjectBranch
							key={child.key}
							node={child}
							path={path}
							hrefFor={hrefFor}
							showCodes={showCodes}
						/>
					))}
				</ul>
			</details>
		</li>
	);
}

/** Collapsible arXiv subject tree for sidebars (homepage and /problems). */
export function SubjectTree({
	subjects,
	hrefFor,
	activeCode = '',
	title = 'Subjects',
	leading,
	defaultOpenTop = false,
	showCodes = false,
}: {
	subjects: SubjectNode[];
	hrefFor: (key: string) => string;
	activeCode?: string;
	title?: string;
	leading?: ReactNode;
	defaultOpenTop?: boolean;
	showCodes?: boolean;
}) {
	if (!subjects.length && !leading) return null;
	const path = activeCode ? subjectPath(subjects, activeCode) : [];
	return (
		<section className="sidebar-section" aria-label={title}>
			<h2 className="sidebar-heading">{title}</h2>
			<ul className="sidebar-list">
				{leading}
				{subjects.map((node) => (
					<SubjectBranch
						key={node.key}
						node={node}
						path={path}
						hrefFor={hrefFor}
						top
						defaultOpenTop={defaultOpenTop}
						showCodes={showCodes}
					/>
				))}
			</ul>
		</section>
	);
}
