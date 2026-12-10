package main

import (
	"bytes"
	"errors"
	"fmt"
	"image"
	_ "image/jpeg"
	_ "image/png"
	"io"
	"net/http"
	"os"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5"
)

const maxCoverBytes = 5 * 1024 * 1024
const maxCoverDimension = 4096

const coverSuffix = ".cover"

func trackCover(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		w.Header().Set("Allow", "GET, HEAD")
		fail(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	id := strings.TrimSuffix(strings.TrimPrefix(r.URL.Path, "/tracks/"), "/cover")
	trackID, err := strconv.Atoi(id)
	if err != nil || trackID <= 0 {
		fail(w, http.StatusBadRequest, "invalid track id")
		return
	}

	w.Header().Set("Cache-Control", "no-cache")
	var path string
	err = db.QueryRow(r.Context(), "SELECT path FROM track_files WHERE track_id=$1", trackID).Scan(&path)
	if errors.Is(err, pgx.ErrNoRows) {
		w.WriteHeader(http.StatusNotFound)
		return
	}
	if err != nil {
		fail(w, http.StatusInternalServerError, "cannot find cover")
		return
	}
	file, err := os.Open(path + coverSuffix)
	if errors.Is(err, os.ErrNotExist) {
		w.WriteHeader(http.StatusNotFound)
		return
	}
	if err != nil {
		fail(w, http.StatusInternalServerError, "cannot open cover")
		return
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		fail(w, http.StatusInternalServerError, "cannot read cover")
		return
	}
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("ETag", fmt.Sprintf(`"%x-%x"`, info.ModTime().UnixNano(), info.Size()))
	http.ServeContent(w, r, info.Name(), info.ModTime(), file)
}

func readTrackCover(w http.ResponseWriter, r *http.Request) ([]byte, bool) {
	file, _, err := r.FormFile("cover")
	if errors.Is(err, http.ErrMissingFile) {
		return nil, true
	}
	if err != nil {
		fail(w, http.StatusBadRequest, "Не удалось прочитать обложку")
		return nil, false
	}
	defer file.Close()

	data, err := io.ReadAll(io.LimitReader(file, maxCoverBytes+1))
	if err != nil {
		fail(w, http.StatusBadRequest, "Не удалось прочитать изображение")
		return nil, false
	}
	if len(data) > maxCoverBytes {
		fail(w, http.StatusRequestEntityTooLarge, "Обложка должна быть не больше 5 МБ")
		return nil, false
	}
	config, format, err := image.DecodeConfig(bytes.NewReader(data))
	if err != nil || (format != "jpeg" && format != "png") {
		fail(w, http.StatusUnsupportedMediaType, "Выбери изображение JPG или PNG")
		return nil, false
	}
	if config.Width > maxCoverDimension || config.Height > maxCoverDimension {
		fail(w, http.StatusBadRequest, "Размер изображения должен быть не больше 4096 × 4096")
		return nil, false
	}
	if _, _, err := image.Decode(bytes.NewReader(data)); err != nil {
		fail(w, http.StatusBadRequest, "Не удалось прочитать изображение")
		return nil, false
	}
	return data, true
}
