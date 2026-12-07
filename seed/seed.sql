INSERT INTO artists (name, description, image_url) VALUES
('Vector Field', 'Synthwave project', 'https://example.com/vf.jpg'),
('Lunar Kite', 'Ambient duo', 'https://example.com/lk.jpg');

INSERT INTO albums (artist_id, title, release_year, cover_url) VALUES
(1, 'Neon Drift', 2023, 'https://example.com/neon.jpg'),
(1, 'Midnight Protocol', 2024, 'https://example.com/midnight.jpg'),
(2, 'Glass Horizon', 2022, 'https://example.com/glass.jpg');

INSERT INTO tracks (artist_id, album_id, title, duration_sec, lyrics, file_path) VALUES
(1, 1, 'Neon Drift', 210, 'city lights are calling me', '/data/audio/seed/neon.wav'),
(1, 1, 'Afterglow', 185, 'we are running through the night', '/data/audio/seed/afterglow.wav'),
(1, 2, 'Midnight Protocol', 240, 'protocol engaged', '/data/audio/seed/midnight.wav'),
(2, 3, 'Glass Horizon', 300, 'horizon line is breaking', '/data/audio/seed/glass.wav'),
(2, 3, 'Silent Orbit', 270, 'silent orbit around you', '/data/audio/seed/orbit.wav');