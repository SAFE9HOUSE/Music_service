package main

import (
	"encoding/json"
	"log"
	"net/http"
	"os"
)

func health(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]any{
		"status":  "success",
		"data":    map[string]string{"service": "streaming"},
		"error":   nil,
		"content": nil,
	})
}

func main() {
	port := os.Getenv("PORT")
	if port == "" {
		port = "8004"
	}
	mux := http.NewServeMux()
	mux.HandleFunc("/health", health)
	log.Printf("streaming-service listening on :%s", port)
	log.Fatal(http.ListenAndServe(":"+port, mux))
}
