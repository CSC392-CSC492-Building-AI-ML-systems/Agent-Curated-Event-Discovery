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
	reason TEXT,
	reason_detail TEXT,
	rank_position INTEGER,
	PRIMARY KEY(user_id, event_id),
	FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE,
	FOREIGN KEY (event_id) REFERENCES Event(id) ON DELETE CASCADE
);

CREATE TABLE togatherevent_to_event (
  togathereventid TEXT NOT NULL,
  eventid         INTEGER NOT NULL,
  PRIMARY KEY (togathereventid),
  FOREIGN KEY (togathereventid) REFERENCES togatherevent(id) ON DELETE CASCADE,
  FOREIGN KEY (eventid) REFERENCES event(id) ON DELETE CASCADE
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

CREATE TABLE IF NOT EXISTS public.recommendation_refresh (
    user_id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ
);