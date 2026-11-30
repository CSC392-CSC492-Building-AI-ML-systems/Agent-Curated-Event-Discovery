-- uses postgis

CREATE TABLE IF NOT EXISTS TogatherEvent (
	id TEXT NOT NULL,
	name TEXT NOT NULL,
	description TEXT,
	startDate TEXT,
	endDate TEXT,
	locationName TEXT,
	insertedDate DATE DEFAULT CURRENT_DATE,
	PRIMARY KEY (id)
);

-- if the event is online put the address as "online"
CREATE TABLE IF NOT EXISTS Venue (
	id SERIAL,
	name TEXT NOT NULL,
	address TEXT NOT NULL,
	coordinates GEOGRAPHY,
	PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS Organizer (
	id SERIAL,
	name TEXT NOT NULL,
	email TEXT,
	phone TEXT,
	website TEXT,
	instagram TEXT,
	facebook TEXT,
	twitter TEXT,
	linkedin TEXT,
	tiktok TEXT,
	PRIMARY KEY(id)
);

CREATE TABLE IF NOT EXISTS Tag (
	id SERIAL,
	name TEXT,
	PRIMARY KEY(id)
);

CREATE TABLE IF NOT EXISTS Event (
	id SERIAL,
	name TEXT NOT NULL,
	description TEXT NOT NULL,
	startDate DATE NOT NULL,
	endDate DATE NOT NULL,
	startTime TIME,
	endTime TIME,
	venue INTEGER NOT NULL,
	organizer INTEGER,
	price DECIMAL(6, 2),
	link TEXT NOT NULL,
	eighteenPlus BOOLEAN NOT NULL,
	saves INTEGER,
	clicks INTEGER,
	PRIMARY KEY(id),
	FOREIGN KEY (venue) REFERENCES Venue(id) ON DELETE RESTRICT,
	FOREIGN KEY (organizer) REFERENCES Organizer(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS EventTags (
	eventId INTEGER,
	tagId INTEGER,
	PRIMARY KEY(eventId, tagId),
	FOREIGN KEY (eventId) REFERENCES Event(id) ON DELETE CASCADE,
	FOREIGN KEY (tagId) REFERENCES Tag(id) ON DELETE CASCADE
);

CREATE TABLE event_saved (
    user_id UUID NOT NULL,
    event_id INTEGER NOT NULL,
    timestamp TIMESTAMP NOT NULL,
    PRIMARY KEY(user_id, event_id) DEFAULT now(),
    FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE,
    FOREIGN KEY (event_id) REFERENCES Event(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS user_recommended_events (
	user_id UUID NOT NULL,
	event_id INTEGER NOT NULL,
	rejected BOOLEAN NOT NULL DEFAULT FALSE,
	description TEXT,
	rank_position INTEGER CHECK (rank_position > 0),
	evidence JSONB,
	PRIMARY KEY(user_id, event_id),
	FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE,
	FOREIGN KEY (event_id) REFERENCES Event(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS event_trending (
	event_id INTEGER NOT NULL,
	score FLOAT NOT NULL,
	updated_at DATE DEFAULT CURRENT_DATE,
	FOREIGN KEY (event_id) REFERENCES Event(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS event_popular (
	event_id INTEGER NOT NULL,
	score FLOAT NOT NULL,
	updated_at DATE DEFAULT CURRENT_DATE,
	FOREIGN KEY (event_id) REFERENCES Event(id) ON DELETE CASCADE
);

-- Durable recommendation feedback; apply migration 008 for backfill and RLS.
CREATE TABLE IF NOT EXISTS public.event_rejection (
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES public.event(id) ON DELETE CASCADE,
    reason VARCHAR(20) CHECK (reason IS NULL OR reason IN ('not_interested', 'date', 'location', 'price')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, event_id)
);

-- Automatic recommendation refresh; see migration 009.
CREATE TABLE IF NOT EXISTS public.recommendation_refresh (
    user_id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    requested_version BIGINT NOT NULL DEFAULT 1,
    completed_version BIGINT NOT NULL DEFAULT 0,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    claimed_version BIGINT,
    claim_token UUID,
    lease_expires_at TIMESTAMPTZ,
    error VARCHAR(200),
    CHECK (completed_version >= 0 AND requested_version >= completed_version),
    CHECK (claimed_version IS NULL OR claimed_version <= requested_version)
);
CREATE INDEX IF NOT EXISTS recommendation_refresh_pending_idx
ON public.recommendation_refresh (requested_at, user_id)
WHERE requested_version > completed_version;
ALTER TABLE public.recommendation_refresh ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.recommendation_refresh FROM PUBLIC, anon, authenticated;
COMMENT ON TABLE public.recommendation_refresh IS
    'Backend-only, versioned recommendation refresh queue. Settings writes enqueue transactionally; worker leases prevent duplicate claims.';

-- Backend-only content judgments; see migration 010.
CREATE TABLE IF NOT EXISTS public.recommendation_score (
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES public.event(id) ON DELETE CASCADE,
    input_hash VARCHAR(64) NOT NULL CHECK (input_hash ~ '^[0-9a-f]{64}$'),
    score DOUBLE PRECISION NOT NULL CHECK (score >= 0 AND score <= 4),
    confidence DOUBLE PRECISION NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, event_id)
);
ALTER TABLE public.recommendation_score ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.recommendation_score FROM PUBLIC, anon, authenticated;
