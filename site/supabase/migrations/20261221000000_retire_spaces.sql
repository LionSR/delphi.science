-- Retire private Spaces. Production held one empty non-forum space when this was written.
-- Remove any non-forum topics explicitly before dropping the column; dropping a foreign-key column does not cascade rows.
delete from open_index.topics where space_id <> 'forum';
alter table open_index.topics drop column space_id;
drop table open_index.space_members;
drop table open_index.spaces;
drop function open_index.can_read(text, text);
drop function open_index.log_member_event();
