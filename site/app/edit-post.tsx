'use client';

import { useRef, useState, type FormEvent } from 'react';
import { useRouter } from 'next/navigation';
import { savePostEdit } from './actions.ts';
import { clearEditDraft, readEditDraft, writeEditDraft, type EditDraft } from '#lib/posts/edit-drafts.ts';
import { stored } from '#lib/posts/drafts.ts';
import type { PostFeedback } from '#lib/posts/feedback.ts';
import { PostFeedbackText } from './post-feedback.tsx';
import { MAX_BODY } from '#lib/posts/limits.ts';

export function EditPost({ id, owner, body, revision }: { id: number; owner: string; body: string; revision: string }) {
	const router = useRouter();
	const [editing, setEditing] = useState(false);
	const [draft, setDraft] = useState<EditDraft>({ body, revision });
	const [feedback, setFeedback] = useState<PostFeedback>();
	const [pending, setPending] = useState(false);
	const saving = useRef(false);

	const remember = (value: EditDraft) => {
		setDraft(value);
		stored(() => writeEditDraft(sessionStorage, owner, id, value));
	};
	const close = () => {
		stored(() => clearEditDraft(sessionStorage, owner, id));
		setEditing(false);
	};
	const open = () => {
		setDraft(stored(() => readEditDraft(sessionStorage, owner, id)) ?? { body, revision });
		setFeedback(undefined);
		setEditing(true);
	};
	const cancel = () => {
		close();
		setDraft({ body, revision });
		setFeedback(undefined);
	};
	const save = async (event: FormEvent) => {
		event.preventDefault();
		if (saving.current) return;
		// Feedback stays in place while saving, so a repeated click cannot land on a link beneath the form.
		saving.current = true;
		setPending(true);
		try {
			const result = await savePostEdit({ id, ...draft });
			if (result.ok) {
				close();
				router.refresh();
			} else setFeedback(result.feedback);
		} catch {
			setFeedback({ code: 'editing_unconfirmed', message: 'Could not confirm save.', fix: 'Your draft is kept. Check the post before retrying.' });
		} finally {
			saving.current = false;
			setPending(false);
		}
	};

	if (!editing) return <button className="link" onClick={open}>Edit</button>;
	return <form className="comment-form tex2jax_ignore" onSubmit={save}>
		<fieldset disabled={pending}>
			<textarea autoFocus aria-label="Edit post" required maxLength={MAX_BODY} rows={6} value={draft.body} onChange={e => remember({ ...draft, body: e.target.value })} />
			{feedback && <div role="alert"><PostFeedbackText feedback={feedback} /></div>}
			{draft.revision !== revision && <p role="status">This post was updated since you started editing. Cancel to reload the latest text.</p>}
			<div className="edit-actions">
				<button className="btn-primary" disabled={pending}>{pending ? 'Saving…' : 'Save'}</button>
				<button type="button" disabled={pending} onClick={cancel}>Cancel</button>
			</div>
		</fieldset>
	</form>;
}
