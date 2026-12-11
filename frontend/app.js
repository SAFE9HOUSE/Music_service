// ============================================================
// Music Service — фронт (чистый JS)
// ============================================================

const API = '/api';
let state = {
  token: localStorage.getItem('token') || null,
  username: localStorage.getItem('username') || null,
  userId: null,
  role: 'user',
  currentTrack: null,
  currentView: 'home',
  libraryIds: new Set(),   
  queue: [],               
  queueIndex: -1,
};

async function refreshLibraryIds() {
  try {
    const tracks = await api('/catalog/library');
    state.libraryIds = new Set(tracks.map(t => t.id));
  } catch (_) {
    state.libraryIds = new Set();
  }
}

async function toggleLike(trackId, btn) {
  const inLib = state.libraryIds.has(trackId);
  try {
    if (inLib) {
      await api(`/catalog/library/${trackId}`, { method: 'DELETE' });
      state.libraryIds.delete(trackId);
      if (btn) { btn.textContent = '♡'; btn.classList.remove('liked'); }
    } else {
      await api(`/catalog/library/${trackId}`, { method: 'POST' });
      state.libraryIds.add(trackId);
      if (btn) { btn.textContent = '♥'; btn.classList.add('liked'); }
    }
  } catch (err) {
    alert(err.message);
  }
}

// ---------- helpers ----------
const $ = (sel) => document.querySelector(sel);
const el = (tag, cls, html) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html !== undefined) e.innerHTML = html;
  return e;
};

function fmtTime(sec) {
  if (!sec || isNaN(sec)) return '0:00';
  const m = Math.floor(sec / 60);
  const s = Math.floor(sec % 60);
  return `${m}:${s.toString().padStart(2, '0')}`;
}

// градиент по хешу id (Вариант А)
function coverGradient(id) {
  const palettes = [
    ['#8b5cf6', '#6d28d9'], ['#ec4899', '#8b5cf6'], ['#06b6d4', '#3b82f6'],
    ['#f59e0b', '#ef4444'], ['#10b981', '#06b6d4'], ['#6366f1', '#8b5cf6'],
  ];
  const [a, b] = palettes[id % palettes.length];
  return `linear-gradient(135deg, ${a}, ${b})`;
}
function coverLetter(title) {
  return (title || '♪').trim().charAt(0).toUpperCase();
}

// ---------- api ----------
async function api(path, opts = {}) {
  const headers = opts.headers || {};
  if (state.token) headers['Authorization'] = `Bearer ${state.token}`;
  if (opts.body && !(opts.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(opts.body);
  }
  const res = await fetch(API + path, { ...opts, headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = data.error || data.detail || `Ошибка ${res.status}`;
    throw new Error(msg);
  }
  return data.data;
}

// ---------- auth ----------
function showAuth() {
  document.body.classList.add('ready');
  $('#auth-screen').classList.remove('hidden');
  $('#app').classList.add('hidden');
}
function showApp() {
  document.body.classList.add('ready');
  $('#auth-screen').classList.add('hidden');
  $('#app').classList.remove('hidden');
  $('#username-display').textContent = state.username || '';
  $('.nav-btn[data-view="upload"]').classList.toggle('hidden', !canManageTracks());
  $('.nav-btn[data-view="users"]').classList.toggle('hidden', state.role !== 'admin');
}

function canManageTracks() {
  return state.role === 'manager' || state.role === 'admin';
}

function setProfile(profile) {
  state.username = profile.username;
  state.userId = profile.id;
  state.role = profile.role;
  localStorage.setItem('username', profile.username);
}

$('#tab-login').onclick = () => {
  $('#tab-login').classList.add('active');
  $('#tab-register').classList.remove('active');
  $('#form-login').classList.remove('hidden');
  $('#form-register').classList.add('hidden');
};
$('#tab-register').onclick = () => {
  $('#tab-register').classList.add('active');
  $('#tab-login').classList.remove('active');
  $('#form-register').classList.remove('hidden');
  $('#form-login').classList.add('hidden');
};

$('#form-login').onsubmit = async (e) => {
  e.preventDefault();
  $('#login-error').textContent = '';
  try {
    const data = await api('/auth/login', {
      method: 'POST',
      body: {
        login: $('#login-email').value.trim(),
        password: $('#login-password').value,
      },
    });
    state.token = data.access_token;
    localStorage.setItem('token', state.token);
    // профиль
    setProfile(await api('/auth/me'));
    await refreshLibraryIds();
    showApp();
    $('.nav-btn[data-view="home"]').click();
  } catch (err) {
    $('#login-error').textContent = err.message;
  }
};

$('#form-register').onsubmit = async (e) => {
  e.preventDefault();
  $('#reg-error').textContent = '';
  try {
    await api('/auth/register', {
      method: 'POST',
      body: {
        email: $('#reg-email').value.trim(),
        username: $('#reg-username').value.trim(),
        password: $('#reg-password').value,
      },
    });
    // авто-логин
    const data = await api('/auth/login', {
      method: 'POST',
      body: {
        email: $('#reg-email').value.trim(),
        password: $('#reg-password').value,
      },
    });
    state.token = data.access_token;
    localStorage.setItem('token', state.token);
    setProfile(await api('/auth/me'));
    await refreshLibraryIds();
    showApp();
    $('.nav-btn[data-view="home"]').click();
  } catch (err) {
    $('#reg-error').textContent = err.message;
  }
};

$('#logout-btn').onclick = async () => {
  try { await api('/auth/logout', { method: 'POST' }); } catch (_) {}
  state.token = null;
  state.username = null;
  state.userId = null;
  state.role = 'user';
  localStorage.removeItem('token');
  localStorage.removeItem('username');

  // остановить музыку и сбросить плеер
  audio.pause();
  state.currentTrack = null;
  audio.removeAttribute('src');
  audio.load();
  state.queue = [];
  state.queueIndex = -1;
  $('#player-title').textContent = 'Ничего не играет';
  $('#player-artist').textContent = '';
  $('#player-cover').textContent = '♪';
  $('#player-cover').style.background = 'var(--accent-grad)';
  setPlaybackButton(false);
  $('#player-error').textContent = '';
  $('#seek').value = 0;
  $('#current-time').textContent = '0:00';
  $('#duration').textContent = '0:00';

  localStorage.removeItem('currentTrack');
  localStorage.removeItem('queue');
  localStorage.removeItem('queueIndex');
  localStorage.removeItem('currentView');
  
  // сброс навигации
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
  document.querySelector('.nav-btn[data-view="home"]')?.classList.add('active');
  showAuth();
};

// ---------- navigation ----------
document.querySelectorAll('.nav-btn').forEach((btn) => {
  btn.onclick = () => {
    if (btn.classList.contains('hidden')) return;
    document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    const view = btn.dataset.view;
    state.currentView = view;
    localStorage.setItem('currentView', view); 
    if (view === 'home') loadHome();
    if (view === 'library') loadLibrary();
    if (view === 'playlists') loadPlaylists();
    if (view === 'upload') loadUploadForm();
    if (view === 'users') loadUsers();
  };
});

// ---------- home / search ----------
let homePage = 1;
const HOME_LIMIT = 50;

async function loadHome(page = 1) {
  homePage = page;
  $('#content').innerHTML = '<div class="placeholder">Загрузка...</div>';
  try {
    const offset = (page - 1) * HOME_LIMIT;
    const data = await api(`/catalog/tracks?limit=${HOME_LIMIT}&offset=${offset}`);
    renderTracks(data.items || []);
    renderPagination(data.total, page, HOME_LIMIT);
  } catch (err) {
    $('#content').innerHTML = `<div class="error-box">${err.message}</div>`;
  }
}

function renderPagination(total, currentPage, limit) {
  const totalPages = Math.ceil(total / limit);
  if (totalPages <= 1) return;

  const nav = el('div', 'pagination');

  if (currentPage > 1) {
    const prev = el('button', 'btn-ghost', '← Назад');
    prev.onclick = () => loadHome(currentPage - 1);
    nav.appendChild(prev);
  }

  for (let p = 1; p <= totalPages; p++) {
    // эллипсис для длинных списков
    if (totalPages > 7 && Math.abs(p - currentPage) > 2 && p !== 1 && p !== totalPages) {
      if (p === 2 || p === totalPages - 1) {
        const dots = el('span', '', '…');
        dots.style.padding = '0 6px';
        dots.style.color = 'var(--text-dim)';
        nav.appendChild(dots);
      }
      continue;
    }
    const btn = el('button', p === currentPage ? 'btn-accent' : 'btn-ghost', String(p));
    btn.onclick = () => loadHome(p);
    nav.appendChild(btn);
  }

  if (currentPage < totalPages) {
    const next = el('button', 'btn-ghost', 'Вперёд →');
    next.onclick = () => loadHome(currentPage + 1);
    nav.appendChild(next);
  }

  $('#content').appendChild(nav);
}

const SEARCH_LIMIT = 40;

$('#search-btn').onclick = doSearch;
$('#search-input').onkeydown = (e) => { if (e.key === 'Enter') doSearch(); };

function doSearch() {
  const q = $('#search-input').value.trim();
  const type = $('#search-type').value;
  if (!q) return;
  return loadSearchPage(q, type, 1);
}

async function loadSearchPage(q, type, page, loadingText = 'Поиск...') {
  const content = $('#content');
  const loading = el('div', 'placeholder', loadingText);
  content.replaceChildren(loading);

  const params = new URLSearchParams({
    q,
    type,
    page: String(page),
    limit: String(SEARCH_LIMIT),
  });

  try {
    const data = await api(`/search/search?${params}`);
    if (loading.parentNode !== content) return;

    if (type === 'artist') renderArtists(data.results || []);
    else renderTracks(data.results || []);

    renderSearchPagination(data.total, page, (nextPage) => {
      return loadSearchPage(q, type, nextPage, loadingText);
    });
  } catch (err) {
    if (loading.parentNode !== content) return;
    const error = el('div', 'error-box');
    error.textContent = err.message;
    content.replaceChildren(error);
  }
}

function renderSearchPagination(total, page, onPageChange) {
  const totalPages = Math.ceil(total / SEARCH_LIMIT);
  if (totalPages <= 1) return;

  const nav = el('nav', 'search-pagination');
  nav.setAttribute('aria-label', 'Страницы списка');

  const prev = el('button', 'btn-ghost', '← Назад');
  prev.disabled = page === 1;
  prev.onclick = () => onPageChange(page - 1);

  const status = el('span', '', `Страница ${page} из ${totalPages}`);

  const next = el('button', 'btn-ghost', 'Вперёд →');
  next.disabled = page >= totalPages;
  next.onclick = () => onPageChange(page + 1);

  nav.append(prev, status, next);
  $('#content').appendChild(nav);
}

// ---------- render: tracks ----------
function renderTrackCover(cover, track, lazy = false) {
  cover.style.background = coverGradient(track.id);
  cover.textContent = coverLetter(track.title);

  const image = el('img', 'track-cover-image');
  image.alt = '';
  if (lazy) image.loading = 'lazy';
  image.onload = () => {
    if (image.parentNode !== cover) return;
    cover.replaceChildren(image);
    image.classList.add('loaded');
  };
  image.onerror = () => image.remove();
  cover.appendChild(image);
  image.src = `${API}/stream/tracks/${track.id}/cover`;
}

function renderTracks(tracks) {
  if (!tracks.length) {
    $('#content').innerHTML = '<div class="placeholder">Ничего не найдено</div>';
    return;
  }
  const grid = el('div', 'cards-grid');
  tracks.forEach((t) => {
    const card = el('div', 'card');
    card.innerHTML = `
      <div class="card-cover"></div>
      <div class="card-title">${escapeHtml(t.title)}</div>
      <div class="card-sub">${escapeHtml(t.artist_name || '')}</div>
      <div class="card-actions">
        <button class="play-btn" title="Играть">▶</button>
        <button class="like-btn" title="В библиотеку">♡</button>
      </div>`;
    renderTrackCover(card.querySelector('.card-cover'), t, true);

    card.querySelector('.play-btn').onclick = (e) => {
      e.stopPropagation();
      playTrack(t, tracks, tracks.indexOf(t));
    };
    const likeBtn = card.querySelector('.like-btn');
    const liked = state.libraryIds.has(t.id);
    likeBtn.textContent = liked ? '♥' : '♡';
    if (liked) likeBtn.classList.add('liked');
    likeBtn.onclick = (e) => { e.stopPropagation(); toggleLike(t.id, likeBtn); };
    card.onclick = () => openTrackModal(t);
    grid.appendChild(card);
  });
  $('#content').innerHTML = '';
  $('#content').appendChild(grid);
}

function renderArtists(artists) {
  if (!artists.length) {
    $('#content').innerHTML = '<div class="placeholder">Ничего не найдено</div>';
    return;
  }
  const grid = el('div', 'cards-grid');
  artists.forEach((a) => {
    const card = el('div', 'card');
    card.innerHTML = `
      <div class="card-cover" style="background:${coverGradient(a.id)}">${coverLetter(a.name)}</div>
      <div class="card-title">${escapeHtml(a.name)}</div>
      <div class="card-sub">Исполнитель</div>`;
    card.onclick = () => loadArtist(a.id);
    grid.appendChild(card);
  });
  $('#content').innerHTML = '';
  $('#content').appendChild(grid);
}

// ---------- artist / album ----------
async function loadArtist(id) {
  $('#content').innerHTML = '<div class="placeholder">Загрузка...</div>';
  try {
    const artist = await api(`/catalog/artists/${id}`);
    const albums = await api(`/catalog/artists/${id}/albums`);
    let html = `<div class="page-title">${escapeHtml(artist.name)}</div>`;
    if (artist.description) html += `<p style="color:var(--text-dim);margin-bottom:20px">${escapeHtml(artist.description)}</p>`;
    $('#content').innerHTML = html;
    if (!albums.length) {
      $('#content').appendChild(el('div', 'placeholder', 'Нет альбомов'));
      return;
    }
    const grid = el('div', 'cards-grid');
    albums.forEach((al) => {
      const card = el('div', 'card');
      card.innerHTML = `
        <div class="card-cover" style="background:${coverGradient(al.id)}">${coverLetter(al.title)}</div>
        <div class="card-title">${escapeHtml(al.title)}</div>
        <div class="card-sub">${al.release_year || ''} · ${al.tracks_count} треков</div>`;
      card.onclick = () => loadAlbum(al.id);
      grid.appendChild(card);
    });
    $('#content').appendChild(grid);
  } catch (err) {
    $('#content').innerHTML = `<div class="error-box">${err.message}</div>`;
  }
}

async function loadAlbum(id) {
  $('#content').innerHTML = '<div class="placeholder">Загрузка...</div>';
  try {
    const album = await api(`/catalog/albums/${id}`);
    $('#content').innerHTML = `<div class="page-title">${escapeHtml(album.title)}</div>`;
    const list = el('div', 'list');
    (album.tracks || []).forEach((t, i) => {
      const item = el('div', 'list-item');
      item.innerHTML = `
        <span class="idx">${i + 1}</span>
        <span class="title">${escapeHtml(t.title)}</span>
        <span class="dur">${fmtTime(t.duration_sec)}</span>`;
      item.onclick = () => playTrack({ ...t, artist_name: '', album_title: album.title }, album.tracks, i);
      list.appendChild(item);
    });
    $('#content').appendChild(list);
  } catch (err) {
    $('#content').innerHTML = `<div class="error-box">${err.message}</div>`;
  }
}

// ---------- player ----------
const audio = $('#audio');
let seeking = false;

function setPlaybackButton(playing) {
  const button = $('#play-pause');
  button.textContent = playing ? '⏸' : '▶';
  button.setAttribute('aria-label', playing ? 'Поставить на паузу' : 'Воспроизвести');
}

function showPlaybackError() {
  audio.pause();
  setPlaybackButton(false);
  $('#player-error').textContent = 'Не удалось воспроизвести трек';
}

async function playAudio() {
  const track = state.currentTrack;
  $('#player-error').textContent = '';
  if (audio.error) audio.load();
  try {
    await audio.play();
  } catch (err) {
    // Changing tracks or pausing can cancel an in-progress play request.
    if (err.name !== 'AbortError' && track === state.currentTrack) showPlaybackError();
  }
}

function playTrack(t, queue = null, index = 0) {
  state.currentTrack = t;
  if (queue && queue.length) {
    state.queue = queue;
    state.queueIndex = index;
  } else {
    state.queue = [t];
    state.queueIndex = 0;
  }

  $('#player-title').textContent = t.title;
  $('#player-artist').textContent = t.artist_name || '';
  renderTrackCover($('#player-cover'), t);

  $('#seek').value = 0;
  $('#current-time').textContent = '0:00';
  $('#duration').textContent = '0:00';

  audio.src = `${API}/stream/tracks/${t.id}/stream`;
  setPlaybackButton(false);
  playAudio();

  localStorage.setItem('currentTrack', JSON.stringify(t));
  localStorage.setItem('queue', JSON.stringify(state.queue));
  localStorage.setItem('queueIndex', String(state.queueIndex));
  localStorage.removeItem('currentTime');   // ← ДОБАВЬ: новый трек — с начала
}

$('#player-info').onclick = async () => {
  if (!state.currentTrack) return;
  // если в текущем треке нет lyrics — дозапросим
  let t = state.currentTrack;
  if (!t.lyrics) {
    try { t = await api(`/catalog/tracks/${t.id}`); }
    catch (_) {}
  }
  openTrackModal(t);
};

$('#play-pause').onclick = () => {
  if (!state.currentTrack) return;
  if (audio.paused) playAudio();
  else audio.pause();
};

audio.onplaying = () => {
  if (audio.paused || audio.error) return;
  setPlaybackButton(true);
  $('#player-error').textContent = '';
};
audio.onpause = () => setPlaybackButton(false);
audio.onerror = () => {
  if (state.currentTrack && audio.error) showPlaybackError();
};

$('#prev-btn').onclick = () => {
  if (!audio.src) return;
  if (audio.currentTime > 3) {
    audio.currentTime = 0;
  } else if (state.queue && state.queueIndex > 0) {
    const prev = state.queue[state.queueIndex - 1];
    playTrack(prev, state.queue, state.queueIndex - 1);
  } else {
    audio.currentTime = 0;
  }
};

$('#next-btn').onclick = () => {
  if (!audio.src) return;
  // если есть следующий в очереди — играем его
  if (state.queue && state.queueIndex >= 0 && state.queueIndex < state.queue.length - 1) {
    const next = state.queue[state.queueIndex + 1];
    playTrack(next, state.queue, state.queueIndex + 1);
  } else {
    // иначе — в конец текущего
    audio.currentTime = audio.duration || 0;
  }
};

audio.ontimeupdate = () => {
  if (seeking) return;
  const d = audio.duration || 0;
  $('#current-time').textContent = fmtTime(audio.currentTime);
  $('#duration').textContent = fmtTime(d);
  if (d) $('#seek').value = (audio.currentTime / d) * 100;
};
audio.onloadedmetadata = () => {
  $('#duration').textContent = fmtTime(audio.duration);
  $('#seek').value = 0;
  $('#current-time').textContent = '0:00';
};
audio.onended = () => {
  setPlaybackButton(false);
  if (state.queue && state.queueIndex >= 0 && state.queueIndex < state.queue.length - 1) {
    const next = state.queue[state.queueIndex + 1];
    playTrack(next, state.queue, state.queueIndex + 1);
  }
};

$('#seek').oninput = () => { seeking = true; };
$('#seek').onchange = () => {
  const d = audio.duration || 0;
  audio.currentTime = (parseFloat($('#seek').value) / 100) * d;
  seeking = false;
};

$('#volume').oninput = () => {
  audio.volume = parseFloat($('#volume').value);
  localStorage.setItem('volume', String(audio.volume));
};

// ---------- library ----------
async function loadLibrary() {
  $('#content').innerHTML = '<div class="placeholder">Загрузка...</div>';
  try {
    const tracks = await api('/catalog/library');
    if (!tracks.length) {
      $('#content').innerHTML = '<div class="placeholder">Библиотека пуста</div>';
      return;
    }
    $('#content').innerHTML = '<div class="page-title">📚 Библиотека</div>';
    const list = el('div', 'list');
    tracks.forEach((t) => {
      const item = el('div', 'list-item');
      item.innerHTML = `<span class="title">${escapeHtml(t.title)}</span>
      <span class="dur">${fmtTime(t.duration_sec)}</span>
      <button class="btn-ghost remove-lib-btn" title="В библиотеке" style="padding:4px 10px">✕</button>`;
      item.onclick = (e) => {
        if (e.target.classList.contains('remove-lib-btn')) return;
        playTrack(t, tracks, tracks.indexOf(t));
      };
      item.querySelector('.remove-lib-btn').onclick = async (e) => {
        e.stopPropagation();
        try {
          await api(`/catalog/library/${t.id}`, { method: 'DELETE' });
          state.libraryIds.delete(t.id);
          loadLibrary();
        } catch (err) { alert(err.message); }
      };
      list.appendChild(item);
    });
    $('#content').appendChild(list);
  } catch (err) {
    $('#content').innerHTML = `<div class="error-box">${err.message}</div>`;
  }
}

// ---------- playlists ----------
async function loadPlaylists() {
  $('#content').innerHTML = '<div class="placeholder">Загрузка...</div>';
  try {
    const playlists = await api('/catalog/playlists');
    $('#content').innerHTML = '<div class="page-title">🎧 Плейлисты</div>';
    const createBox = el('div', 'form-row');
    createBox.innerHTML = `
      <input type="text" id="new-playlist-title" placeholder="Название нового плейлиста">
      <button class="btn-accent" id="create-playlist-btn" style="margin-top:8px">Создать</button>`;
    $('#content').appendChild(createBox);
    $('#create-playlist-btn').onclick = async () => {
      const title = $('#new-playlist-title').value.trim();
      if (!title) return;
      try { await api('/catalog/playlists', { method: 'POST', body: { title } }); loadPlaylists(); }
      catch (err) { alert(err.message); }
    };
    if (!playlists.length) {
      $('#content').appendChild(el('div', 'placeholder', 'Плейлистов пока нет'));
      return;
    }
    const list = el('div', 'list');
    playlists.forEach((p) => {
      const item = el('div', 'list-item');
      item.innerHTML = `<span class="title">${escapeHtml(p.title)}</span>
      <span class="dur">${p.tracks_count} треков</span>
      <button class="btn-ghost remove-playlist-btn" title="Удалить плейлист" style="padding:4px 10px">✕</button>`;
      item.onclick = (e) => {
        if (e.target.classList.contains('remove-playlist-btn')) return;
        loadPlaylist(p.id);
      };
      item.querySelector('.remove-playlist-btn').onclick = async (e) => {
        e.stopPropagation();
        if (!confirm(`Удалить плейлист «${p.title}»?`)) return;
        try {
          await api(`/catalog/playlists/${p.id}`, { method: 'DELETE' });
          loadPlaylists();
        } catch (err) { alert(err.message); }
      };
      list.appendChild(item);
    });
    $('#content').appendChild(list);
  } catch (err) {
    $('#content').innerHTML = `<div class="error-box">${err.message}</div>`;
  }
}

async function loadPlaylist(id) {
  $('#content').innerHTML = '<div class="placeholder">Загрузка...</div>';
  try {
    const pl = await api(`/catalog/playlists/${id}`);
    $('#content').innerHTML = `<div class="page-title">${escapeHtml(pl.title)}</div>`;
    if (!pl.tracks || !pl.tracks.length) {
      $('#content').appendChild(el('div', 'placeholder', 'В плейлисте нет треков'));
    } else {
      const list = el('div', 'list');
      pl.tracks.forEach((t) => {
        const item = el('div', 'list-item');
        item.innerHTML = `<span class="title">${escapeHtml(t.title)}</span>
          <span class="dur">${fmtTime(t.duration_sec)}</span>
          <button class="btn-ghost remove-track-btn" title="Убрать из плейлиста" style="padding:4px 10px">✕</button>`;
        item.onclick = (e) => {
          if (e.target.classList.contains('remove-track-btn')) return;
          playTrack(t, pl.tracks, pl.tracks.indexOf(t));
        };
        item.querySelector('.remove-track-btn').onclick = async (e) => {
          e.stopPropagation();
          try {
            await api(`/catalog/playlists/${id}/tracks/${t.id}`, { method: 'DELETE' });
            loadPlaylist(id);
          } catch (err) { alert(err.message); }
        };
        list.appendChild(item);
      });
      $('#content').appendChild(list);
    }
    const back = el('button', 'btn-ghost', '← К плейлистам');
    back.style.marginTop = '20px';
    back.onclick = loadPlaylists;
    $('#content').appendChild(back);
  } catch (err) {
    $('#content').innerHTML = `<div class="error-box">${err.message}</div>`;
  }
}

// ---------- upload ----------
const COVER_LIMIT = 5 * 1024 * 1024;

function loadUploadForm() {
  $('#content').innerHTML = `
    <div class="page-title">⬆️ Загрузить трек</div>
    <form id="upload-form" style="max-width:520px">
      <div class="form-row"><label>Название трека</label><input id="up-title" required></div>
      <div class="form-row"><label>Исполнитель</label><input id="up-artist" required></div>
      <div class="form-row"><label>Текст песни (опционально)</label><textarea id="up-lyrics" rows="3"></textarea></div>
      <div class="form-row"><label>Файл (mp3, flac, wav, ≤50 МБ)</label><input type="file" id="up-file" accept=".mp3,.flac,.wav" required></div>
      <div class="form-row">
        <label for="up-cover">Обложка (необязательно, JPG или PNG до 5 МБ)</label>
        <input type="file" id="up-cover" accept="image/jpeg,image/png,.jpg,.jpeg,.png">
        <div id="up-cover-preview"></div>
        <p class="auth-error" id="up-cover-error" role="status"></p>
      </div>
      <div class="checkbox-row"><input type="checkbox" id="up-rights"><label for="up-rights">Подтверждаю наличие прав на публикацию</label></div>
      <p class="auth-error" id="up-error" style="text-align:left; margin-bottom:10px"></p>
      <button type="submit" class="btn-accent">Загрузить</button>
    </form>`;
  const coverInput = $('#up-cover');
  const preview = $('#up-cover-preview');
  const coverError = $('#up-cover-error');
  coverInput.onchange = async () => {
    const file = coverInput.files[0];
    preview.replaceChildren();
    coverError.textContent = '';
    if (!file || file.size > COVER_LIMIT) {
      if (file) coverError.textContent = 'Обложка должна быть не больше 5 МБ';
      return;
    }

    const image = el('img', 'upload-cover-preview');
    image.alt = 'Предпросмотр обложки';
    const url = URL.createObjectURL(file);
    try {
      image.src = url;
      await image.decode();
      if (coverInput.files[0] === file) preview.replaceChildren(image);
    } catch (_) {
      if (coverInput.files[0] === file) coverError.textContent = 'Не удалось открыть изображение';
    } finally {
      URL.revokeObjectURL(url);
    }
  };

  $('#upload-form').onsubmit = async (e) => {
    e.preventDefault();
    $('#up-error').textContent = '';
    if (!$('#up-rights').checked) { $('#up-error').textContent = 'Подтвердите права'; return; }
    const cover = coverInput.files[0];
    if (cover && cover.size > COVER_LIMIT) {
      $('#up-error').textContent = 'Обложка должна быть не больше 5 МБ';
      return;
    }
    const fd = new FormData();
    fd.append('title', $('#up-title').value.trim());
    fd.append('artist', $('#up-artist').value.trim());
    fd.append('lyrics', $('#up-lyrics').value.trim());
    fd.append('rights_confirmed', 'true');
    fd.append('file', $('#up-file').files[0]);
    if (cover) fd.append('cover', cover);
    try {
      const res = await api('/stream/upload', { method: 'POST', body: fd });
      $('#content').innerHTML = `
      <div class="success-box">Трек загружен! ID: ${res.track_id}</div>
      <button class="btn-accent" id="goto-home-btn" style="margin-top:12px">На главную</button>`;
      $('#goto-home-btn').onclick = () => {
        document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
        document.querySelector('.nav-btn[data-view="home"]')?.classList.add('active');
        loadHome();
      };
    } catch (err) { $('#up-error').textContent = err.message; }
  };
}

async function loadUsers() {
  const content = $('#content');
  const loading = el('div', 'placeholder', 'Загрузка пользователей...');
  content.replaceChildren(loading);
  try {
    const users = await api('/auth/users');
    if (loading.parentNode !== content) return;
    const list = el('div', 'cards-grid user-management');
    users.forEach((user) => list.appendChild(renderUserForm(user)));
    content.replaceChildren(el('div', 'page-title', 'Пользователи'), list);
  } catch (err) {
    if (loading.parentNode === content) {
      loading.textContent = err.message;
    }
  }
}

function renderUserForm(user) {
  const form = el('form', 'card user-form');
  form.innerHTML = `
    <div class="user-account-label"></div>
    <label class="form-row">Имя <input name="username" minlength="2" maxlength="100" required></label>
    <label class="form-row">Новый пароль <input name="password" type="password" minlength="8" maxlength="72" autocomplete="new-password"></label>
    <button class="btn-accent" type="submit">Сохранить</button>
    <button class="btn-ghost" type="button">Удалить аккаунт</button>
    <p class="auth-error" role="status"></p>`;
  form.querySelector('.user-account-label').textContent = `${user.email} · ${user.role}`;
  const { username, password } = form.elements;
  const saveButton = form.querySelector('[type="submit"]');
  const deleteButton = form.querySelector('[type="button"]');
  const message = form.querySelector('[role="status"]');
  const isSelf = user.id === state.userId;
  const path = `/auth/users/${user.id}`;
  username.value = user.username;
  deleteButton.hidden = isSelf;

  async function run(action) {
    saveButton.disabled = true;
    deleteButton.disabled = true;
    message.textContent = '';
    try {
      await action();
    } catch (err) {
      message.textContent = err.message;
    } finally {
      saveButton.disabled = false;
      deleteButton.disabled = false;
    }
  }

  form.onsubmit = (event) => {
    event.preventDefault();
    const body = { username: username.value.trim() };
    if (password.value) body.password = password.value;
    return run(async () => {
      const updated = await api(path, { method: 'PATCH', body });
      password.value = '';
      if (isSelf && body.password) {
        await $('#logout-btn').onclick();
      } else {
        if (isSelf) {
          setProfile(updated);
          showApp();
        }
        message.textContent = 'Сохранено';
      }
    });
  };
  deleteButton.onclick = () => {
    if (!confirm(`Удалить аккаунт «${username.value}»?`)) return;
    return run(async () => {
      await api(path, { method: 'DELETE' });
      form.remove();
    });
  };
  return form;
}

// ---------- utils ----------
function escapeHtml(s) {
  return String(s || '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

// ---------- track modal ----------
function openTrackModal(t) {
  $('#modal-title').textContent = t.title;
  $('#modal-artist').textContent = t.artist_name || '';
  $('#modal-cover').style.background = coverGradient(t.id);
  $('#modal-cover').textContent = coverLetter(t.title);
  $('#modal-lyrics').textContent = t.lyrics || 'Текст песни не указан';
  $('#track-modal').classList.remove('hidden');
  $('#track-management').classList.toggle('hidden', !canManageTracks());
  if (canManageTracks()) setupTrackManagement(t);

  $('#modal-play').onclick = () => {
    playTrack(t);
    closeTrackModal();
  };

  const liked = state.libraryIds.has(t.id);
  $('#modal-like').textContent = liked ? '♥ В библиотеке' : '♡ В библиотеку';
  $('#modal-like').classList.toggle('liked', liked);
  $('#modal-like').onclick = async () => {
    await toggleLike(t.id, null);
    const nowLiked = state.libraryIds.has(t.id);
    $('#modal-like').textContent = nowLiked ? '♥ В библиотеке' : '♡ В библиотеку';
    $('#modal-like').classList.toggle('liked', nowLiked);
  };

  $('#modal-add-playlist').onclick = async () => {
    try {
      const playlists = await api('/catalog/playlists');
      if (!playlists.length) { alert('Нет плейлистов. Создай в разделе «Плейлисты»'); return; }
      const titles = playlists.map((p, i) => `${i+1}. ${p.title}`).join('\n');
      const choice = prompt(`В какой плейлист добавить?\n${titles}\nВведи номер:`);
      const idx = parseInt(choice) - 1;
      if (isNaN(idx) || !playlists[idx]) return;
      await api(`/catalog/playlists/${playlists[idx].id}/tracks`, {
        method: 'POST', body: { track_id: t.id }
      });
      alert('Добавлено в плейлист');
    } catch (err) { alert(err.message); }
  };
}

function setupTrackManagement(track) {
  const form = $('#track-edit-form');
  const { title, artist, lyrics } = form.elements;
  const saveButton = form.querySelector('[type="submit"]');
  const deleteButton = $('#track-delete');
  const error = $('#track-management-error');
  title.value = track.title;
  artist.value = track.artist_name || '';
  lyrics.value = track.lyrics || '';
  error.textContent = '';
  saveButton.disabled = false;
  deleteButton.disabled = false;

  async function run(action) {
    saveButton.disabled = true;
    deleteButton.disabled = true;
    error.textContent = '';
    try {
      await action();
      closeTrackModal();
      $('.nav-btn[data-view="home"]').click();
    } catch (err) {
      error.textContent = err.message;
    } finally {
      saveButton.disabled = false;
      deleteButton.disabled = false;
    }
  }

  form.onsubmit = (event) => {
    event.preventDefault();
    return run(() => api(`/catalog/tracks/${track.id}`, {
      method: 'PUT',
      body: { title: title.value.trim(), artist_name: artist.value.trim(), lyrics: lyrics.value },
    }));
  };
  deleteButton.onclick = () => {
    if (!confirm(`Удалить трек «${track.title}»?`)) return;
    return run(() => api(`/stream/tracks/${track.id}`, { method: 'DELETE' }));
  };
}

function closeTrackModal() {
  $('#track-modal').classList.add('hidden');
}

$('#modal-close').onclick = closeTrackModal;
document.querySelector('.modal-backdrop').onclick = closeTrackModal;
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closeTrackModal();
});

// ---------- init ----------
(async function init() {
  if (state.token) {
    try {
      setProfile(await api('/auth/me'));
      await refreshLibraryIds();
      showApp();
      
      const savedView = localStorage.getItem('currentView') || 'home';
      const btn = [...document.querySelectorAll('.nav-btn:not(.hidden)')]
        .find((item) => item.dataset.view === savedView);
      (btn || $('.nav-btn[data-view="home"]')).click();
    } catch (_) {
      state.token = null;
      localStorage.removeItem('token');
      showAuth();
    }
  } else {
    showAuth();
  }

  // восстановить плеер
  const savedTrack = localStorage.getItem('currentTrack');
  if (savedTrack) {
    try {
      const t = JSON.parse(savedTrack);
      const savedQueue = JSON.parse(localStorage.getItem('queue') || '[]');
      const savedIndex = parseInt(localStorage.getItem('queueIndex') || '0');
      state.queue = savedQueue;
      state.queueIndex = savedIndex;
      state.currentTrack = t;
      $('#player-title').textContent = t.title;
      $('#player-artist').textContent = t.artist_name || '';
      renderTrackCover($('#player-cover'), t);
      audio.src = `${API}/stream/tracks/${t.id}/stream`;

      const savedTime = parseFloat(localStorage.getItem('currentTime') || '0');
      if (savedTime > 0) {
        audio.addEventListener('loadedmetadata', () => {
          audio.currentTime = Math.min(savedTime, audio.duration - 1);
        }, { once: true });
      }
    } catch (_) {}
  }

  // восстановить громкость
  const savedVolume = localStorage.getItem('volume');
  if (savedVolume !== null) {
    const v = parseFloat(savedVolume);
    audio.volume = v;
    $('#volume').value = v;
  }
})();

window.addEventListener('beforeunload', () => {
  if (audio.src && !audio.paused) {
    localStorage.setItem('currentTime', String(audio.currentTime));
  }
}); 
