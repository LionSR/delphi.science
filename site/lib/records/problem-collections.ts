// Named problem collections (`problem.collection`) shown on /problems and search headings.

export const COLLECTION_NAMES: Record<string, string> = {
	oberwolfach: 'Oberwolfach Reports',
	amr: 'AMR Open Problem Lists',
	aim: 'AIM Workshop Lists',
	kourovka: 'Kourovka Notebook',
	oeis: 'OEIS Conjectures',
	kirby: 'Kirby’s Topology List',
	'written-on-the-wall-ii': 'Written on the Wall II',
	green: 'Ben Green’s Open Problems',
	'physics-commons-tasks': 'Physics Commons Tasks',
	mathoverflow: 'MathOverflow',
	darpa: 'DARPA Challenges',
	'tnlean-peps': 'PEPS Open Problems',
	hilbert: 'Hilbert’s Problems',
	millennium: 'Millennium Prize Problems',
	guy: 'Guy’s Number Theory',
	smale: 'Smale’s Problems',
	'tnlean-many-body': 'TNLean Many-Body',
	'tao-optimization-constants': 'Tao’s Optimization Constants',
	landau: 'Landau’s Problems',
	'hardy-littlewood': 'Hardy–Littlewood Conjectures',
	litt: 'Litt’s Problems',
	'physics-commons': 'Physics Commons',
	'open-problem-garden': 'Open Problem Garden',
	'open-quantum-problems': 'Open Quantum Problems',
	qiqc: 'QIQCOP Zoo',
	'physics-open-problems': 'Physics Open Problems',
	'iqoqi-oqp': 'IQOQI Vienna Open Quantum Problems',
	iamp: 'IAMP Mathematical Physics Archive',
};

/** Collections that mirror a single indexed source already listed under Catalogs. */
export const CATALOG_MIRROR_COLLECTIONS = new Set([
	'physics-commons',
	'open-problem-garden',
	'open-quantum-problems',
	'qiqc',
	'physics-open-problems',
	'iqoqi-oqp',
	'iamp',
]);

export function collectionName(slug: string): string {
	const key = slug.trim().toLowerCase();
	return COLLECTION_NAMES[key] ?? slug.replace(/[-_]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}
