INSERT INTO track_files (track_id, path, format, size_bytes, duration_sec, owner_id) VALUES
(1, '/data/audio/seed/neon.wav', 'wav', 0, 30, 0),
(2, '/data/audio/seed/afterglow.wav', 'wav', 0, 25, 0),
(3, '/data/audio/seed/midnight.wav', 'wav', 0, 35, 0),
(4, '/data/audio/seed/glass.wav', 'wav', 0, 40, 0),
(5, '/data/audio/seed/orbit.wav', 'wav', 0, 28, 0)
ON CONFLICT (track_id) DO NOTHING;