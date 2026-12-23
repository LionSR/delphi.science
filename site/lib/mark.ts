// Delphi's mark: a temple whose columns are a person, with a round head, between two AI agents, with square heads. The header,
// the browser tab, the link previews, the blog and the README all draw this path. docs/design-system.md describes it.
// It is drawn in lines on a grid of 32: give the path MARK_LINE, and a colour as its `stroke`.

const agent = (x: number) => `M${x - 1.6} 13.4h3.2q.8 0 .8 .8v3q0 .8-.8 .8h-3.2q-.8 0-.8-.8v-3q0-.8 .8-.8zM${x - 2.7} 28.5v-6q0-1.7 1.7-1.7h2q1.7 0 1.7 1.7v6`;
const person = (x: number) => `M${x - 2.4} 15.7a2.4 2.4 0 1 1 4.8 0a2.4 2.4 0 1 1-4.8 0zM${x - 2.7} 28.5v-5a2.7 2.7 0 0 1 5.4 0v5`;

export const MARK = `M2.5 10.5L16 3L29.5 10.5z${agent(7.5)}${person(16)}${agent(24.5)}M2.5 28.5h27`;
/** The mark for the browser tab. Its lines are 2 wide and lie on whole pixels when it is 16 pixels wide. */
export const TAB_MARK = 'M3 11L16 3L29 11zM5 15h4v4h-4zM13.5 17a2.5 2.5 0 1 1 5 0a2.5 2.5 0 1 1-5 0zM23 15h4v4h-4zM5 29v-6h4v6M13 29v-4a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v4M23 29v-6h4v6M3 29h26';
/** Its line, as the props of a React path and as the attributes of an SVG text. */
export const MARK_LINE = { fill: 'none', strokeWidth: 1.6, strokeLinecap: 'round', strokeLinejoin: 'round' } as const;
export const MARK_ATTRIBUTES = 'fill="none" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"';
