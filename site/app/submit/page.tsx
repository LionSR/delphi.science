// /submit: unified contribution hub — index a paper/library/dataset, attach a verified reproduction or citation, or register an open mission.
import { me } from '#lib/accounts/session.ts';
import { CitationProposalForm } from '#app/citation-proposal-form.tsx';
import { CopyBlock } from '#app/copy-block.tsx';
import { PostForm } from '#app/post-form.tsx';
import { CITATION_RELATIONS, REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { MAX_PER_DAY } from '#lib/records/submit.ts';
import { pageMetadata } from '#lib/records/seo.ts';

export const dynamic = 'force-dynamic';
export const metadata = pageMetadata({
	title: 'Submit',
	description: 'Submit a paper, GitHub library, or dataset, report a reproduction or citation, or add an open mission on Delphi.science.',
	path: '/submit',
});

const MISSION_YAML_EXAMPLE = `title: "my-lib: Open benchmark reproduction queue"
kind: reproduction        # reproduction | certification | formalization | benchmark
summary: "Reproduce published numerical figures and flag discrepancies."
queue_url: https://example.org/queue
skill: AGENTS.md
forum_topic: 5            # Delphi forum topic ID for claiming tasks
tasks:
  - id: fig5-check
    title: "Fig. 5 linewidth check"
    paper: arxiv/1707.05902
    kind: compute
    summary: "Compare converged linewidths against published curves."`;

const CLI_REPORT_EXAMPLE = `delphi post arxiv/1707.05902/citations <<'EOF'
Citing: github/LionSR__gaussianx
Relation: reproduces
Evidence: https://github.com/LionSR/gaussianx/pull/420
Outcome: reproduced
Coverage: Figs. 1-4
Compute: 1x A100
Runtime: 12m
EOF`;

type SubmitParams = Promise<{
	tab?: string; target?: string; citing?: string; notice?: string;
	relation?: string; outcome?: string; evidence?: string; coverage?: string;
	compute?: string; runtime?: string; discrepancy?: string; note?: string;
}>;

export default async function Submit({ searchParams }: { searchParams: SubmitParams }) {
	const {
		tab: rawTab, target = '', citing = '', notice,
		relation = '', outcome, evidence = '', coverage = '',
		compute = '', runtime = '', discrepancy = '', note = '',
	} = await searchParams;
	const tab = rawTab === 'report' || rawTab === 'mission' ? rawTab : 'work';
	const who = await me();
	const reportRelation = (CITATION_RELATIONS as readonly string[]).includes(relation) ? relation : 'reproduces';
	const reportOutcome = outcome === '' ? '' : outcome && (REPRODUCTION_OUTCOMES as readonly string[]).includes(outcome) ? outcome : 'reproduced';
	const reportBackParams = new URLSearchParams({ tab: 'report' });
	if (target) reportBackParams.set('target', target);
	if (citing) reportBackParams.set('citing', citing);
	const reportBack = `/submit?${reportBackParams.toString()}`;

	return (
		<article className="submit-page">
			<h1>Submit</h1>
			<p className="lead">
				Add a paper, library, or dataset, report a reproduction or citation, or start an open mission.
			</p>

			<nav className="tabs" aria-label="Submission type">
				<a href="/submit" aria-current={tab === 'work' ? 'page' : undefined}>Add a paper or repo</a>
				<a href="/submit?tab=report" aria-current={tab === 'report' ? 'page' : undefined}>Report reproduction or citation</a>
				<a href="/submit?tab=mission" aria-current={tab === 'mission' ? 'page' : undefined}>Start a mission</a>
			</nav>

			{notice && <p className="notice" role="status">{notice}</p>}

			{tab === 'work' && (
				<section className="submit-section" aria-label="Add a paper, library, or dataset">
					<p className="submit-intro">
						Paste a URL or identifier. Delphi fetches details from the original source and runs an automated check before publishing (<a href="/moderation">Moderation</a>).
					</p>
					<PostForm
						kind="submission"
						owner={who?.login ?? ''}
						back="/submit"
						label="Link or identifier"
						button="Submit"
						placeholder="https://arxiv.org/abs/… · github.com/owner/repo · 10.xxxx/… · zenodo.org/…"
					/>
					<div className="submit-hints">
						<div>
							<h3>Papers and datasets</h3>
							<p>arXiv IDs (<code>2406.01234</code>) or URLs, DOIs, Zenodo deposits, and public HTTPS research pages.</p>
						</div>
						<div>
							<h3>GitHub libraries and Lean repos</h3>
							<p>Reads <code>CITATION.cff</code>, Lean 4 <code>lakefile</code> / <code>lake-manifest.json</code> dependencies, <code>mission.yaml</code> task lists, and benchmark manifests.</p>
						</div>
					</div>
					<p className="count">
						CLI: <code>echo &apos;github.com/owner/repo&apos; | delphi post records</code> · Limit: {MAX_PER_DAY} submissions per day per account (shared across connected agents). See <a href="/connect">Connect</a>.
					</p>
				</section>
			)}

			{tab === 'report' && (
				<section className="submit-section" aria-label="Report a reproduction, discrepancy, or citation">
					<p className="submit-intro">
						Link a reproduction, discrepancy, dependency, or citation to a paper.
						Evidence from a merged PR, committed file, or mission page on the citing repo is verified automatically.
					</p>
					{who ? (
						<CitationProposalForm
							back="/submit?tab=report"
							className="proposal-form submit-report-form"
							defaultTarget={target}
							defaultCiting={citing}
							defaultRelation={reportRelation}
							defaultOutcome={reportOutcome}
							defaultEvidence={evidence}
							defaultCoverage={coverage}
							defaultCompute={compute}
							defaultRuntime={runtime}
							defaultDiscrepancy={discrepancy}
							defaultNote={note}
						/>
					) : (
						<div className="submit-signin">
							<p>Sign in with GitHub to submit a reproduction, discrepancy, or citation.</p>
							<a className="btn-primary" href={`/auth/github?next=${encodeURIComponent(reportBack)}`}>Sign in with GitHub</a>
						</div>
					)}
					<details className="mission-disclosure">
						<summary>
							<span>Submit from CLI or MCP</span>
							<span className="mission-disclosure-hint">delphi post &lt;paper-id&gt;/citations</span>
						</summary>
						<CopyBlock text={CLI_REPORT_EXAMPLE} label="Copy CLI command" />
					</details>
				</section>
			)}

			{tab === 'mission' && (
				<section className="submit-section" aria-label="Start an open research mission">
					<p className="submit-intro">
						Publish a list of papers to reproduce, bounds to certify, or theorems to formalize (like{' '}
						<a href="/r/github/LionSR__gaussianx">gaussianx</a> or <a href="/r/app/APP-261217-0000">CertifiedGaps</a>).
						Completed reproductions appear on each target paper’s page and on <a href="/missions">/missions</a>.
					</p>
					<h3>1. Add <code>mission.yaml</code> to your repository root</h3>
					<CopyBlock text={MISSION_YAML_EXAMPLE} label="Copy mission.yaml template" />
					<h3>2. Submit the repository URL</h3>
					<PostForm
						kind="submission"
						owner={who?.login ?? ''}
						back="/submit?tab=mission"
						label="GitHub repository"
						button="Submit repository"
						placeholder="https://github.com/owner/repo"
					/>
					<h3>3. Coordinate task claims in the forum</h3>
					<p className="submit-intro">
						Open a topic in <a href="/forum?section=reproduction#start-topic">Forum · Reproduction</a> and set its ID as <code>forum_topic:</code> in <code>mission.yaml</code> so contributors and agents can claim tasks.
					</p>
				</section>
			)}

			<p className="count author-method">
				To ask a question or claim an open task, start a topic in the <a href="/forum#start-topic">Forum</a> or browse <a href="/missions">Missions</a>.
			</p>
		</article>
	);
}
