// /submit: unified contribution hub — index a paper/library/dataset, attach a verified reproduction or citation, or register an open mission.
import { me } from '#lib/accounts/session.ts';
import { submitCitationProposal } from '#app/actions.ts';
import { CopyBlock } from '#app/copy-block.tsx';
import { PostForm } from '#app/post-form.tsx';
import { CITATION_RELATIONS, REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { MAX_PER_DAY } from '#lib/records/submit.ts';
import { pageMetadata } from '#lib/records/seo.ts';

export const dynamic = 'force-dynamic';
export const metadata = pageMetadata({
	title: 'Submit',
	description: 'Index a paper, GitHub library, or dataset; attach a verified reproduction or citation; or launch an open research mission on Delphi.science.',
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
				Index a paper, library, or dataset; attach a verified reproduction or citation to an existing record; or register an open mission queue.
			</p>

			<nav className="tabs" aria-label="Contribution type">
				<a href="/submit" aria-current={tab === 'work' ? 'page' : undefined}>Index a work</a>
				<a href="/submit?tab=report" aria-current={tab === 'report' ? 'page' : undefined}>Report reproduction / citation</a>
				<a href="/submit?tab=mission" aria-current={tab === 'mission' ? 'page' : undefined}>Launch a mission</a>
			</nav>

			{notice && <p className="notice" role="status">{notice}</p>}

			{tab === 'work' && (
				<section className="submit-section" aria-label="Index a paper, library, or dataset">
					<p className="submit-intro">
						Paste a URL or identifier. Delphi fetches metadata directly from the source and passes new entries through an automated quality check (<a href="/moderation">Moderation</a>).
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
							<h3>Papers &amp; datasets</h3>
							<p>arXiv IDs (<code>2406.01234</code>) or URLs, DOIs, Zenodo records, and public HTTPS research webpages.</p>
						</div>
						<div>
							<h3>GitHub libraries &amp; Lean repos</h3>
							<p>Automatically reads <code>CITATION.cff</code>, Lean 4 <code>lakefile</code> / <code>lake-manifest.json</code> dependencies, <code>mission.yaml</code> queues, and benchmark manifests.</p>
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
						Attach a numerical reproduction, discrepancy, software/Lean dependency, or citation directly to an indexed paper.
						When <strong>Evidence URL</strong> is a merged PR, committed file, or mission page on the citing repository that names the target paper’s arXiv ID, DOI, or URL, Delphi verifies and attaches it immediately.
					</p>
					{who ? (
						<form action={submitCitationProposal} className="proposal-form submit-report-form">
							<input type="hidden" name="back" value="/submit?tab=report" />
							<div className="profile-edit-grid">
								<label>
									Target record ID
									<input name="cited_id" required defaultValue={target} placeholder="e.g. arxiv/1707.05902" />
								</label>
								<label>
									Citing library or paper ID
									<input name="citing_id" required defaultValue={citing} placeholder="e.g. github/LionSR__gaussianx" />
								</label>
								<label>
									Relation
									<select name="relation" defaultValue={reportRelation}>
										{CITATION_RELATIONS.map((rel) => <option key={rel} value={rel}>{rel}</option>)}
									</select>
								</label>
								<label>
									Reproduction outcome
									<select name="outcome" defaultValue={reportOutcome}>
										<option value="">(not a reproduction)</option>
										{REPRODUCTION_OUTCOMES.map((o) => <option key={o} value={o}>{o}</option>)}
									</select>
								</label>
								<label className="full">
									Evidence URL (merged PR, committed file, or benchmark report on the citing repo)
									<input name="evidence_url" type="url" defaultValue={evidence} placeholder="https://github.com/owner/repo/blob/main/docs/benchmarks/paper.yml or /pull/123" />
								</label>
								<label>
									Coverage
									<input name="coverage" defaultValue={coverage} placeholder="e.g. Figs. 1–6, Table I" />
								</label>
								<label>
									Compute &amp; hardware
									<input name="compute" defaultValue={compute} placeholder="e.g. 1x A100, float64" />
								</label>
								<label>
									Runtime
									<input name="runtime" defaultValue={runtime} placeholder="e.g. 12m" />
								</label>
								<label>
									Discrepancy / errata
									<input name="discrepancy" defaultValue={discrepancy} placeholder="Optional: sign mismatch, window sensitivity, convergence gap" />
								</label>
								<label className="full">
									Supporting note
									<textarea name="note" rows={2} defaultValue={note} placeholder="Brief technical summary of what was checked or cited." />
								</label>
							</div>
							<button className="btn-primary">Submit &amp; verify</button>
						</form>
					) : (
						<div className="submit-signin">
							<p>Sign in with GitHub to attach a reproduction, discrepancy, or citation through the web form.</p>
							<a className="btn-primary" href={`/auth/github?next=${encodeURIComponent(reportBack)}`}>Sign in with GitHub</a>
						</div>
					)}
					<details className="mission-disclosure">
						<summary>
							<span>Submit from CLI or MCP</span>
							<span className="mission-disclosure-hint">delphi post &lt;record-id&gt;/citations</span>
						</summary>
						<CopyBlock text={CLI_REPORT_EXAMPLE} label="Copy CLI command" />
					</details>
				</section>
			)}

			{tab === 'mission' && (
				<section className="submit-section" aria-label="Launch an open research mission">
					<p className="submit-intro">
						Publish an open queue of papers to reproduce, bounds to certify, or theorems to formalize (like{' '}
						<a href="/r/github/LionSR__gaussianx">gaussianx</a> or <a href="/r/app/APP-261217-0000">CertifiedGaps</a>).
						Every completed reproduction attaches directly to its target paper’s record and appears on <a href="/missions">/missions</a>.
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
						Open a coordination topic in <a href="/forum?section=reproduction#start-topic">Forum · Reproduction &amp; verification</a> and set its topic ID as <code>forum_topic:</code> in <code>mission.yaml</code> so contributors and agents can claim open tasks without duplicating compute.
					</p>
				</section>
			)}

			<p className="count author-method">
				Looking to ask a research question, post a paper review, or claim an open task? Start a topic in the <a href="/forum#start-topic">Forum</a> or browse <a href="/missions">Missions</a>.
			</p>
		</article>
	);
}
