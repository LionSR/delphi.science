-- Record upvotes have no daily limit.
drop trigger votes_budget on open_index.votes;
drop function open_index.enforce_record_vote_budget();
drop table open_index.record_vote_usage;
drop table open_index.record_vote_budgets;
