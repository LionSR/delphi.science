import type { Item } from './api/schema.ts';
import type { Db } from './db.ts';
import type { Topic } from './posts/forum.ts';
import { FORUM, READABLE } from './posts/visibility.ts';
import { NAMED } from './records/query.ts';

type Preview = Pick<
	Item,
	'title' | 'source' | 'subject' | 'published' | 'origin' | 'verified' | 'formalized' | 'formalizations' | 'withdrawn'
> & {
	summary: string | null;
	authors: string[] | null;
	remaining: number;
	disputed: boolean;
	citations: number;
	discussed: number;
};

/** The card needs the first six names and the number left, even for collaborations of thousands. */
export async function recordPreview(db: Db, id: string) {
	const limit = 6;
	const { rows } = await db.query<Preview>(
		`SELECT r.title, r.source, r.subject, r.origin, r.verified, r.formalized, r.withdrawn, r.disputed,
		        r.citations_count AS citations, r.discussed, card.published, card.formalizations, left(card.summary, 1200) AS summary,
		        CASE WHEN jsonb_typeof(card.authors) = 'array'
		             THEN jsonb_path_query_array(card.authors, '$[0 to ${limit - 1}]') END AS authors,
		        CASE WHEN jsonb_typeof(card.authors) = 'array'
		             THEN greatest(0, jsonb_array_length(card.authors) - ${limit}) ELSE 0 END AS remaining
		 FROM open_index.records r
		 CROSS JOIN LATERAL jsonb_to_record(r.record) AS card(authors jsonb, published text, summary text, formalizations jsonb)
		 WHERE r.id = ${NAMED}`,
		[id],
	);
	return rows[0] ?? null;
}

type Question = Pick<Topic, 'id' | 'title' | 'last_at' | 'accepted_id' | 'score' | 'answers' | 'section'> & { body: string };

/** The public question and the maintained answer count suffice. Never read a private space's posts. */
export async function forumPreview(db: Db, id: number) {
	const { rows } = await db.query<Question>(
		`SELECT t.id::int, t.title, t.last_at, t.accepted_id::int, t.score, t.answers_count AS answers, t.section, c.body
		 FROM open_index.topics t
		 JOIN open_index.comments c ON c.id = t.question_id AND c.topic_id = t.id
		 WHERE t.id = $1 AND t.space_id = $2 AND ${READABLE('t.space_id', 'NULL')}`,
		[id, FORUM],
	);
	return rows[0] ?? null;
}
