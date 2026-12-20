-- Index category filters (e.g. top-nav Libraries link: category:library&sort=cited) so rare categories
-- never fall back to scanning records_published across the entire table.
create index if not exists records_category
  on open_index.records (category, published desc nulls last, id);
