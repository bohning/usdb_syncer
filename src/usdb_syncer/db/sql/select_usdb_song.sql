SELECT
    usdb_song.song_id,
    usdb_song.usdb_mtime,
    usdb_song.artist,
    usdb_song.title,
    usdb_song.language,
    usdb_song.edition,
    usdb_song.golden_notes,
    usdb_song.rating,
    usdb_song.views,
    usdb_song.sample_url,
    usdb_song.year,
    usdb_song.genre,
    usdb_song.creator,
    usdb_song.tags,
    coalesce(
        session_usdb_song.status,
        CASE
            sync_meta.usdb_mtime = usdb_song.usdb_mtime
            WHEN true THEN 1
            WHEN false THEN 2
            ELSE 0
        END
    ) AS status,
    coalesce(session_usdb_song.is_playing, false),
    sync_meta.sync_meta_id,
    sync_meta.song_id,
    sync_meta.usdb_mtime,
    sync_meta.path,
    sync_meta.mtime,
    sync_meta.meta_tags,
    sync_meta.pinned,
    txt.fname,
    txt.mtime,
    txt.resource,
    txt.status,
    audio.fname,
    audio.mtime,
    audio.resource,
    audio.status,
    vocals.fname,
    vocals.mtime,
    vocals.resource,
    vocals.status,
    instrumental.fname,
    instrumental.mtime,
    instrumental.resource,
    instrumental.status,
    video.fname,
    video.mtime,
    video.resource,
    video.status,
    cover.fname,
    cover.mtime,
    cover.resource,
    cover.status,
    cover_dimensions.width,
    cover_dimensions.height,
    background.fname,
    background.mtime,
    background.resource,
    background.status,
    background_dimensions.width,
    background_dimensions.height,
    audio_details.duration,
    audio_details.codec,
    video_details.duration,
    video_details.codec,
    text_details.encoding,
    text_details.newline
FROM
    usdb_song
    LEFT JOIN session_usdb_song ON usdb_song.song_id = session_usdb_song.song_id
    LEFT JOIN active_sync_meta ON usdb_song.song_id = active_sync_meta.song_id
    AND active_sync_meta.rank = 1
    LEFT JOIN sync_meta ON sync_meta.sync_meta_id = active_sync_meta.sync_meta_id
    AND usdb_song.song_id = sync_meta.song_id
    LEFT JOIN resource_file AS txt ON txt.kind = 'txt'
    AND sync_meta.sync_meta_id = txt.sync_meta_id
    LEFT JOIN resource_file AS audio ON audio.kind = 'audio'
    AND sync_meta.sync_meta_id = audio.sync_meta_id
    LEFT JOIN audio_details
    ON audio_details.sync_meta_id = audio.sync_meta_id
    AND audio_details.kind = audio.kind
    LEFT JOIN resource_file AS vocals ON vocals.kind = 'vocals'
    AND sync_meta.sync_meta_id = vocals.sync_meta_id
    LEFT JOIN resource_file AS instrumental ON instrumental.kind = 'instrumental'
    AND sync_meta.sync_meta_id = instrumental.sync_meta_id
    LEFT JOIN resource_file AS video ON video.kind = 'video'
    AND sync_meta.sync_meta_id = video.sync_meta_id
    LEFT JOIN video_details
    ON video_details.sync_meta_id = video.sync_meta_id
    AND video_details.kind = video.kind
    LEFT JOIN text_details
    ON text_details.sync_meta_id = txt.sync_meta_id
    AND text_details.kind = txt.kind
    LEFT JOIN resource_file AS cover ON cover.kind = 'cover'
    AND sync_meta.sync_meta_id = cover.sync_meta_id
    LEFT JOIN image_details AS cover_dimensions
    ON cover_dimensions.sync_meta_id = cover.sync_meta_id
    AND cover_dimensions.kind = cover.kind
    LEFT JOIN resource_file AS background ON background.kind = 'background'
    AND sync_meta.sync_meta_id = background.sync_meta_id
    LEFT JOIN image_details AS background_dimensions
    ON background_dimensions.sync_meta_id = background.sync_meta_id
    AND background_dimensions.kind = background.kind