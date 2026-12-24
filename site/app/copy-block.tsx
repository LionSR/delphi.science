// Text in a box with a Copy button. The text is rendered once, on the server; the button copies it from the page.
import { highlight, type CodeLang } from '#lib/highlight.ts';
import { CopyButton } from './copy-button.tsx';

export function CopyBlock({ text, label, lang }: { text: string; label?: string; lang?: CodeLang }) {
	return (
		<div className="copy-block">
			<pre>
				{lang ? highlight(text, lang).map((piece, i) => (piece.kind ? <span key={i} className={'code-' + piece.kind}>{piece.text}</span> : piece.text)) : text}
			</pre>
			<CopyButton label={label} />
		</div>
	);
}
