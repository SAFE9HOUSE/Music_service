package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/golang-jwt/jwt/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/redis/go-redis/v9"
	"github.com/tcolgate/mp3"
)

var (
	db         *pgxpool.Pool
	rdb        *redis.Client
	audioDir   string
	catalogURL string
	maxUpload  int64
	jwtSecret  string
)

// ---------- helpers ----------
func ok(w http.ResponseWriter, data any) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]any{
		"status": "success", "data": data, "error": nil, "content": nil,
	})
}

func fail(w http.ResponseWriter, code int, msg string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	json.NewEncoder(w).Encode(map[string]any{
		"status": "error", "data": nil, "error": msg, "content": nil,
	})
}

// verifyJWT — простая проверка, что токен есть и не пустой.
// Полную проверку подписи делает auth; здесь для учебного проекта достаточно
// проверить наличие Bearer. (В проде — verify signature.)
func bearerToken(r *http.Request) string {
	h := r.Header.Get("Authorization")
	if strings.HasPrefix(h, "Bearer ") {
		return strings.TrimPrefix(h, "Bearer ")
	}
	return ""
}

func requireAuth(r *http.Request) (string, bool) {
	tok := bearerToken(r)
	if tok == "" {
		return "", false
	}
	return tok, true
}

func parseUserID(tokenStr string) (int, error) {
	claims := jwt.MapClaims{}
	tok, err := jwt.ParseWithClaims(tokenStr, claims, func(t *jwt.Token) (any, error) {
		if _, ok := t.Method.(*jwt.SigningMethodHMAC); !ok {
			return nil, fmt.Errorf("unexpected signing method")
		}
		return []byte(jwtSecret), nil
	})
	if err != nil || !tok.Valid {
		return 0, fmt.Errorf("invalid token")
	}
	if claims["type"] != "access" {
		return 0, fmt.Errorf("not access token")
	}
	sub, ok := claims["sub"].(string)
	if !ok {
		return 0, fmt.Errorf("no sub")
	}
	id, err := strconv.Atoi(sub)
	if err != nil {
		return 0, fmt.Errorf("bad sub")
	}
	return id, nil
}

// ---------- health ----------
func health(w http.ResponseWriter, _ *http.Request) {
	ok(w, map[string]string{"service": "streaming"})
}

// ---------- stream (Range) ----------
func streamTrack(w http.ResponseWriter, r *http.Request) {
	idStr := strings.TrimPrefix(r.URL.Path, "/tracks/")
	idStr = strings.TrimSuffix(idStr, "/stream")
	trackID, err := strconv.Atoi(idStr)
	if err != nil {
		fail(w, 400, "invalid track id")
		return
	}

	ctx := r.Context()
	var path, format string
	err = db.QueryRow(ctx,
		"SELECT path, format FROM track_files WHERE track_id=$1", trackID,
	).Scan(&path, &format)
	if err != nil {
		fail(w, 404, "track file not found")
		return
	}

	f, err := os.Open(path)
	if err != nil {
		fail(w, 404, "file missing on disk")
		return
	}
	defer f.Close()

	stat, _ := f.Stat()
	// http.ServeContent сам обработает Range, Content-Type, Last-Modified
	http.ServeContent(w, r, filepath.Base(path), stat.ModTime(), f)

	// счётчик прослушиваний (ФТ 4.9, ТЗ 7.3)
	go func() {
		c, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		defer cancel()
		rdb.Incr(c, fmt.Sprintf("plays:%d", trackID))
	}()
}

// ---------- download ----------
func downloadTrack(w http.ResponseWriter, r *http.Request) {
	idStr := strings.TrimPrefix(r.URL.Path, "/tracks/")
	idStr = strings.TrimSuffix(idStr, "/download")
	trackID, err := strconv.Atoi(idStr)
	if err != nil {
		fail(w, 400, "invalid track id")
		return
	}
	if _, ok := requireAuth(r); !ok {
		fail(w, 401, "unauthorized")
		return
	}

	ctx := r.Context()
	var path string
	err = db.QueryRow(ctx,
		"SELECT path FROM track_files WHERE track_id=$1", trackID,
	).Scan(&path)
	if err != nil {
		fail(w, 404, "track file not found")
		return
	}

	f, err := os.Open(path)
	if err != nil {
		fail(w, 404, "file missing on disk")
		return
	}
	defer f.Close()

	w.Header().Set("Content-Disposition", fmt.Sprintf(`attachment; filename="track_%d%s"`, trackID, filepath.Ext(path)))
	w.Header().Set("Content-Type", "application/octet-stream")
	io.Copy(w, f)
}

// ---------- plays counter ----------
func playsCount(w http.ResponseWriter, r *http.Request) {
	idStr := strings.TrimPrefix(r.URL.Path, "/tracks/")
	idStr = strings.TrimSuffix(idStr, "/plays")
	trackID, err := strconv.Atoi(idStr)
	if err != nil {
		fail(w, 400, "invalid track id")
		return
	}
	ctx := r.Context()
	n, _ := rdb.Get(ctx, fmt.Sprintf("plays:%d", trackID)).Int64()
	ok(w, map[string]any{"track_id": trackID, "plays": n})
}

// ---------- upload ----------
type catalogTrackReq struct {
	ArtistName string `json:"artist_name"`
	AlbumTitle string `json:"album_title,omitempty"`
	Title      string `json:"title"`
	Duration   int    `json:"duration_sec,omitempty"`
	Lyrics     string `json:"lyrics,omitempty"`
	FilePath   string `json:"file_path"`
	UploadedBy int    `json:"uploaded_by"`
}

func uploadTrack(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		fail(w, 405, "method not allowed")
		return
	}
	tok, okAuth := requireAuth(r)
	if !okAuth {
		fail(w, 401, "unauthorized")
		return
	}
	userID, err := parseUserID(tok)
	if err != nil {
		fail(w, 401, "invalid token")
		return
	}

	const multipartOverhead = 64 * 1024
	r.Body = http.MaxBytesReader(w, r.Body, maxUpload+maxCoverBytes+multipartOverhead)
	if err := r.ParseMultipartForm(8 << 20); err != nil {
		fail(w, 400, "file too large or bad multipart")
		return
	}

	title := r.FormValue("title")
	artistName := r.FormValue("artist")
	lyrics := r.FormValue("lyrics")
	rights := r.FormValue("rights_confirmed")
	if title == "" || artistName == "" {
		fail(w, 400, "title and artist required")
		return
	}
	if rights != "true" {
		fail(w, 400, "you must confirm rights (ФТ 4.7)")
		return
	}

	file, header, err := r.FormFile("file")
	if err != nil {
		fail(w, 400, "file required")
		return
	}
	defer file.Close()
	if header.Size > maxUpload {
		fail(w, http.StatusRequestEntityTooLarge, "audio file too large")
		return
	}

	ext := strings.ToLower(filepath.Ext(header.Filename))
	if ext != ".mp3" && ext != ".flac" && ext != ".wav" {
		fail(w, 400, "only mp3, flac, wav allowed")
		return
	}

	cover, validCover := readTrackCover(w, r)
	if !validCover {
		return
	}

	if err := os.MkdirAll(audioDir, 0o755); err != nil {
		fail(w, 500, "cannot create audio dir")
		return
	}
	fname := fmt.Sprintf("%d%s", time.Now().UnixNano(), ext)
	fullPath := filepath.Join(audioDir, fname)

	dst, err := os.Create(fullPath)
	if err != nil {
		fail(w, 500, "cannot save file")
		return
	}
	uploaded := false
	defer func() {
		if !uploaded {
			os.Remove(fullPath)
			os.Remove(fullPath + coverSuffix)
		}
	}()

	size, err := io.Copy(dst, file)
	closeErr := dst.Close()
	if err != nil || closeErr != nil {
		fail(w, 500, "write error")
		return
	}
	if cover != nil {
		if err := os.WriteFile(fullPath+coverSuffix, cover, 0o644); err != nil {
			fail(w, http.StatusInternalServerError, "Не удалось сохранить обложку")
			return
		}
	}

	duration := detectDuration(fullPath, ext)

	payload := catalogTrackReq{
		ArtistName: artistName,
		Title:      title,
		Duration:   duration,
		Lyrics:     lyrics,
		FilePath:   fullPath,
		UploadedBy: userID,
	}
	body, _ := json.Marshal(payload)
	req, _ := http.NewRequest("POST", catalogURL+"/tracks", strings.NewReader(string(body)))
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		fail(w, 502, "catalog-service unavailable")
		return
	}
	defer resp.Body.Close()
	var catResp map[string]any
	json.NewDecoder(resp.Body).Decode(&catResp)
	if resp.StatusCode >= 400 {
		fail(w, 502, "catalog rejected track")
		return
	}

	trackID := 0
	if data, ok := catResp["data"].(map[string]any); ok {
		if id, ok := data["id"].(float64); ok {
			trackID = int(id)
		}
	}
	if trackID <= 0 {
		fail(w, 502, "catalog did not return a track id")
		return
	}

	ctx := r.Context()
	_, err = db.Exec(ctx,
		`INSERT INTO track_files (track_id, path, format, size_bytes, duration_sec, owner_id)
		 VALUES ($1,$2,$3,$4,$5,$6)`,
		trackID, fullPath, strings.TrimPrefix(ext, "."), size, 0, userID,
	)
	if err != nil {
		log.Printf("db insert track_files: %v", err)
		fail(w, 500, "db error")
		return
	}
	uploaded = true

	ok(w, map[string]any{
		"track_id": trackID,
		"path":     fullPath,
		"size":     size,
	})
}

func detectDuration(path, ext string) int {
	if ext != ".mp3" {
		return 0
	}
	f, err := os.Open(path)
	if err != nil {
		return 0
	}
	defer f.Close()

	d := mp3.NewDecoder(f)
	var total time.Duration
	var frame mp3.Frame
	skipped := 0
	for {
		if err := d.Decode(&frame, &skipped); err != nil {
			break
		}
		total += frame.Duration()
	}
	return int(total.Seconds())
}

// ---------- delete ----------
func deleteTrack(w http.ResponseWriter, r *http.Request) {
	idStr := strings.TrimPrefix(r.URL.Path, "/tracks/")
	trackID, err := strconv.Atoi(idStr)
	if err != nil {
		fail(w, 400, "invalid track id")
		return
	}
	tok, okAuth := requireAuth(r)
	if !okAuth {
		fail(w, 401, "unauthorized")
		return
	}
	userID, err := parseUserID(tok)
	if err != nil {
		fail(w, 401, "invalid token")
		return
	}

	ctx := r.Context()
	var path string
	var ownerID int
	err = db.QueryRow(ctx,
		"SELECT path, owner_id FROM track_files WHERE track_id=$1", trackID,
	).Scan(&path, &ownerID)
	if err != nil {
		fail(w, 404, "track not found")
		return
	}
	if ownerID != userID {
		fail(w, 403, "forbidden")
		return
	}
	if _, err := db.Exec(ctx, "DELETE FROM track_files WHERE track_id=$1", trackID); err != nil {
		fail(w, 500, "db error")
		return
	}
	os.Remove(path)
	os.Remove(path + coverSuffix)
	rdb.Del(ctx, fmt.Sprintf("plays:%d", trackID))
	ok(w, map[string]string{"message": "deleted"})
}

// ---------- router ----------
func router(w http.ResponseWriter, r *http.Request) {
	p := r.URL.Path
	switch {
	case p == "/health":
		health(w, r)
	case strings.HasPrefix(p, "/tracks/") && strings.HasSuffix(p, "/stream"):
		streamTrack(w, r)
	case strings.HasPrefix(p, "/tracks/") && strings.HasSuffix(p, "/download"):
		downloadTrack(w, r)
	case strings.HasPrefix(p, "/tracks/") && strings.HasSuffix(p, "/plays"):
		playsCount(w, r)
	case strings.HasPrefix(p, "/tracks/") && strings.HasSuffix(p, "/cover"):
		trackCover(w, r)
	case p == "/upload":
		uploadTrack(w, r)
	case strings.HasPrefix(p, "/tracks/") && r.Method == http.MethodDelete:
		deleteTrack(w, r)
	default:
		fail(w, 404, "not found")
	}
}

func main() {
	audioDir = os.Getenv("AUDIO_DIR")
	if audioDir == "" {
		audioDir = "/data/audio"
	}
	catalogURL = os.Getenv("CATALOG_URL")
	if catalogURL == "" {
		catalogURL = "http://catalog-service:8002"
	}
	jwtSecret = os.Getenv("JWT_SECRET")
	mb := os.Getenv("MAX_UPLOAD_MB")
	maxMB := int64(50)
	if mb != "" {
		if v, err := strconv.ParseInt(mb, 10, 64); err == nil {
			maxMB = v
		}
	}
	maxUpload = maxMB * 1024 * 1024

	ctx := context.Background()
	var err error
	db, err = pgxpool.New(ctx, os.Getenv("DATABASE_URL"))
	if err != nil {
		log.Fatalf("db: %v", err)
	}
	rdb = redis.NewClient(&redis.Options{Addr: strings.TrimPrefix(os.Getenv("REDIS_URL"), "redis://")})
	if strings.Contains(os.Getenv("REDIS_URL"), "redis://") {
		// упрощённо: парсим redis://host:port/db
		u := strings.TrimPrefix(os.Getenv("REDIS_URL"), "redis://")
		u = strings.Split(u, "/")[0]
		rdb = redis.NewClient(&redis.Options{Addr: u})
	}

	port := os.Getenv("PORT")
	if port == "" {
		port = "8004"
	}
	log.Printf("streaming-service listening on :%s (audio dir=%s)", port, audioDir)
	log.Fatal(http.ListenAndServe(":"+port, http.HandlerFunc(router)))
}
