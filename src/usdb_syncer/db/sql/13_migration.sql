BEGIN;

CREATE TABLE audio_details (
    sync_meta_id INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind = 'audio'),
    duration REAL NOT NULL,
    codec TEXT NOT NULL,
    PRIMARY KEY (sync_meta_id, kind),
    FOREIGN KEY (sync_meta_id, kind)
        REFERENCES resource_file (sync_meta_id, kind)
        ON DELETE CASCADE
);

CREATE TABLE video_details (
    sync_meta_id INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind = 'video'),
    duration REAL NOT NULL,
    codec TEXT NOT NULL,
    PRIMARY KEY (sync_meta_id, kind),
    FOREIGN KEY (sync_meta_id, kind)
        REFERENCES resource_file (sync_meta_id, kind)
        ON DELETE CASCADE
);

CREATE TABLE text_details (
    sync_meta_id INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK (kind = 'txt'),
    encoding TEXT NOT NULL,
    newline TEXT NOT NULL,
    PRIMARY KEY (sync_meta_id, kind),
    FOREIGN KEY (sync_meta_id, kind)
        REFERENCES resource_file (sync_meta_id, kind)
        ON DELETE CASCADE
);

COMMIT;
