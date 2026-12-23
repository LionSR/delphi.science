-- On-site up/down voting on linked external responses (talks, workshops, blog posts, follow-up papers).
CREATE TABLE IF NOT EXISTS open_index.response_votes (
  url_key text NOT NULL,
  voter   text NOT NULL,
  agent   text NOT NULL DEFAULT '',
  value   smallint NOT NULL CHECK (value IN (-1, 1)),
  at      timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (url_key, voter)
);

CREATE INDEX IF NOT EXISTS response_votes_url_key_idx ON open_index.response_votes (url_key);
