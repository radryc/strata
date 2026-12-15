// Command s3-emulator is a tiny, filesystem-backed, path-style S3 server used
// by the local Strata chart in place of MinIO.
//
// It implements the small subset of the S3 API that the MonoFS fetcher's blob
// backend uses: bucket create/head, Get/Put/Head/DeleteObject, conditional
// PutObject (If-Match / If-None-Match), and ListObjectsV2. Requests are not
// authenticated: it is intended for local development and distributed-system
// testing only, never for production.
package main

import (
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"encoding/xml"
	"errors"
	"flag"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

type objectMeta struct {
	Key         string            `json:"key"`
	Size        int64             `json:"size"`
	ETag        string            `json:"etag"`
	ContentType string            `json:"content_type,omitempty"`
	Metadata    map[string]string `json:"metadata,omitempty"`
	Modified    time.Time         `json:"modified"`
}

type store struct {
	root    string
	mu      sync.RWMutex
	buckets map[string]map[string]*objectMeta
}

func newStore(root, defaultBucket string) (*store, error) {
	for _, dir := range []string{"data", "meta", "tmp"} {
		if err := os.MkdirAll(filepath.Join(root, dir), 0o755); err != nil {
			return nil, err
		}
	}
	s := &store{
		root:    root,
		buckets: make(map[string]map[string]*objectMeta),
	}
	s.load()
	if defaultBucket != "" {
		s.ensureBucket(defaultBucket)
	}
	return s, nil
}

func safeSegment(value string) string {
	return url.PathEscape(value)
}

func (s *store) ensureBucket(bucket string) map[string]*objectMeta {
	objects, ok := s.buckets[bucket]
	if !ok {
		objects = make(map[string]*objectMeta)
		s.buckets[bucket] = objects
	}
	_ = os.MkdirAll(filepath.Join(s.root, "data", safeSegment(bucket)), 0o755)
	_ = os.MkdirAll(filepath.Join(s.root, "meta", safeSegment(bucket)), 0o755)
	return objects
}

func (s *store) hashKey(key string) string {
	sum := sha256.Sum256([]byte(key))
	return hex.EncodeToString(sum[:])
}

func (s *store) dataPath(bucket, key string) string {
	return filepath.Join(s.root, "data", safeSegment(bucket), s.hashKey(key))
}

func (s *store) metaPath(bucket, key string) string {
	return filepath.Join(s.root, "meta", safeSegment(bucket), s.hashKey(key)+".json")
}

func (s *store) load() {
	metaRoot := filepath.Join(s.root, "meta")
	bucketDirs, err := os.ReadDir(metaRoot)
	if err != nil {
		return
	}
	for _, bucketDir := range bucketDirs {
		if !bucketDir.IsDir() {
			continue
		}
		bucket, err := url.PathUnescape(bucketDir.Name())
		if err != nil {
			continue
		}
		objects := s.ensureBucket(bucket)
		files, err := os.ReadDir(filepath.Join(metaRoot, bucketDir.Name()))
		if err != nil {
			continue
		}
		for _, file := range files {
			if file.IsDir() || !strings.HasSuffix(file.Name(), ".json") {
				continue
			}
			data, err := os.ReadFile(filepath.Join(metaRoot, bucketDir.Name(), file.Name()))
			if err != nil {
				continue
			}
			var meta objectMeta
			if err := json.Unmarshal(data, &meta); err != nil || meta.Key == "" {
				continue
			}
			if _, err := os.Stat(s.dataPath(bucket, meta.Key)); err != nil {
				continue
			}
			copyMeta := meta
			objects[meta.Key] = &copyMeta
		}
	}
}

func (s *store) cleanupEmptyBucketDirs(bucket string) {
	_ = os.Remove(filepath.Join(s.root, "data", safeSegment(bucket)))
	_ = os.Remove(filepath.Join(s.root, "meta", safeSegment(bucket)))
}

func normalizeETag(value string) string {
	return strings.Trim(strings.TrimSpace(value), `"`)
}

func etagMatches(condition, etag string) bool {
	condition = strings.TrimSpace(condition)
	if condition == "" {
		return true
	}
	if condition == "*" {
		return true
	}
	return normalizeETag(condition) == normalizeETag(etag)
}

type server struct {
	store *store
}

func (s *server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.URL.Path == "/healthz" || r.URL.Path == "/health" {
		w.Header().Set("Content-Type", "text/plain")
		_, _ = io.WriteString(w, "ok\n")
		return
	}

	trimmed := strings.TrimPrefix(r.URL.Path, "/")
	bucket := trimmed
	key := ""
	if idx := strings.IndexByte(trimmed, '/'); idx >= 0 {
		bucket = trimmed[:idx]
		key = trimmed[idx+1:]
	}
	if bucket == "" {
		writeS3Error(w, http.StatusBadRequest, "InvalidRequest", "bucket is required")
		return
	}

	if key == "" {
		s.handleBucket(w, r, bucket)
		return
	}
	s.handleObject(w, r, bucket, key)
}

func (s *server) handleBucket(w http.ResponseWriter, r *http.Request, bucket string) {
	switch r.Method {
	case http.MethodPut:
		s.store.mu.Lock()
		s.store.ensureBucket(bucket)
		s.store.mu.Unlock()
		w.Header().Set("Location", "/"+bucket)
		w.WriteHeader(http.StatusOK)
	case http.MethodHead:
		s.store.mu.RLock()
		_, ok := s.store.buckets[bucket]
		s.store.mu.RUnlock()
		if !ok {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		w.WriteHeader(http.StatusOK)
	case http.MethodGet:
		if _, ok := r.URL.Query()["location"]; ok {
			writeXML(w, struct {
				XMLName xml.Name `xml:"LocationConstraint"`
				Xmlns   string   `xml:"xmlns,attr"`
				Value   string   `xml:",chardata"`
			}{Xmlns: "http://s3.amazonaws.com/doc/2006-03-01/", Value: "us-east-1"})
			return
		}
		s.listObjects(w, r, bucket)
	case http.MethodDelete:
		s.store.mu.Lock()
		objects, ok := s.store.buckets[bucket]
		if !ok {
			s.store.mu.Unlock()
			writeS3Error(w, http.StatusNotFound, "NoSuchBucket", "bucket missing")
			return
		}
		if len(objects) > 0 {
			s.store.mu.Unlock()
			writeS3Error(w, http.StatusConflict, "BucketNotEmpty", "bucket not empty")
			return
		}
		delete(s.store.buckets, bucket)
		s.store.cleanupEmptyBucketDirs(bucket)
		s.store.mu.Unlock()
		w.WriteHeader(http.StatusNoContent)
	default:
		writeS3Error(w, http.StatusMethodNotAllowed, "MethodNotAllowed", "unsupported")
	}
}

func (s *server) handleObject(w http.ResponseWriter, r *http.Request, bucket, key string) {
	switch r.Method {
	case http.MethodPut:
		s.putObject(w, r, bucket, key)
	case http.MethodGet:
		s.getObject(w, r, bucket, key, false)
	case http.MethodHead:
		s.getObject(w, r, bucket, key, true)
	case http.MethodDelete:
		s.deleteObject(w, bucket, key)
	default:
		writeS3Error(w, http.StatusMethodNotAllowed, "MethodNotAllowed", "unsupported")
	}
}

func (s *server) putObject(w http.ResponseWriter, r *http.Request, bucket, key string) {
	tmp, err := os.CreateTemp(filepath.Join(s.store.root, "tmp"), "upload-*")
	if err != nil {
		writeS3Error(w, http.StatusInternalServerError, "InternalError", err.Error())
		return
	}
	tmpName := tmp.Name()
	defer os.Remove(tmpName)

	hasher := sha256.New()
	size, copyErr := io.Copy(io.MultiWriter(tmp, hasher), r.Body)
	closeErr := tmp.Close()
	if copyErr != nil || closeErr != nil {
		writeS3Error(w, http.StatusBadRequest, "InvalidRequest", "read body")
		return
	}
	etag := `"` + hex.EncodeToString(hasher.Sum(nil)) + `"`

	metadata := make(map[string]string)
	for name, values := range r.Header {
		lower := strings.ToLower(name)
		if strings.HasPrefix(lower, "x-amz-meta-") && len(values) > 0 {
			metadata[strings.TrimPrefix(lower, "x-amz-meta-")] = values[0]
		}
	}

	s.store.mu.Lock()
	objects := s.store.ensureBucket(bucket)
	existing, exists := objects[key]
	if r.Header.Get("If-None-Match") == "*" && exists {
		s.store.mu.Unlock()
		writeS3Error(w, http.StatusPreconditionFailed, "PreconditionFailed", "object exists")
		return
	}
	if condition := strings.TrimSpace(r.Header.Get("If-Match")); condition != "" {
		if !exists || (condition != "*" && !etagMatches(condition, existing.ETag)) {
			s.store.mu.Unlock()
			writeS3Error(w, http.StatusPreconditionFailed, "PreconditionFailed", "etag mismatch")
			return
		}
	}

	dataPath := s.store.dataPath(bucket, key)
	if err := os.MkdirAll(filepath.Dir(dataPath), 0o755); err != nil {
		s.store.mu.Unlock()
		writeS3Error(w, http.StatusInternalServerError, "InternalError", err.Error())
		return
	}
	if err := os.Rename(tmpName, dataPath); err != nil {
		s.store.mu.Unlock()
		writeS3Error(w, http.StatusInternalServerError, "InternalError", err.Error())
		return
	}

	meta := &objectMeta{
		Key:         key,
		Size:        size,
		ETag:        etag,
		ContentType: r.Header.Get("Content-Type"),
		Metadata:    metadata,
		Modified:    time.Now().UTC(),
	}
	metaBytes, err := json.Marshal(meta)
	if err != nil {
		s.store.mu.Unlock()
		writeS3Error(w, http.StatusInternalServerError, "InternalError", err.Error())
		return
	}
	metaPath := s.store.metaPath(bucket, key)
	if err := os.MkdirAll(filepath.Dir(metaPath), 0o755); err != nil {
		s.store.mu.Unlock()
		writeS3Error(w, http.StatusInternalServerError, "InternalError", err.Error())
		return
	}
	metaTmp, err := os.CreateTemp(filepath.Dir(metaPath), "meta-*")
	if err != nil {
		s.store.mu.Unlock()
		writeS3Error(w, http.StatusInternalServerError, "InternalError", err.Error())
		return
	}
	metaTmpName := metaTmp.Name()
	if _, err := metaTmp.Write(metaBytes); err != nil {
		metaTmp.Close()
		os.Remove(metaTmpName)
		s.store.mu.Unlock()
		writeS3Error(w, http.StatusInternalServerError, "InternalError", err.Error())
		return
	}
	if err := metaTmp.Close(); err != nil {
		os.Remove(metaTmpName)
		s.store.mu.Unlock()
		writeS3Error(w, http.StatusInternalServerError, "InternalError", err.Error())
		return
	}
	if err := os.Rename(metaTmpName, metaPath); err != nil {
		os.Remove(metaTmpName)
		s.store.mu.Unlock()
		writeS3Error(w, http.StatusInternalServerError, "InternalError", err.Error())
		return
	}
	objects[key] = meta
	s.store.mu.Unlock()

	w.Header().Set("ETag", etag)
	w.WriteHeader(http.StatusOK)
}

func (s *server) getObject(w http.ResponseWriter, r *http.Request, bucket, key string, headOnly bool) {
	s.store.mu.RLock()
	objects, ok := s.store.buckets[bucket]
	if !ok {
		s.store.mu.RUnlock()
		if headOnly {
			w.WriteHeader(http.StatusNotFound)
		} else {
			writeS3Error(w, http.StatusNotFound, "NoSuchBucket", "bucket missing")
		}
		return
	}
	meta, ok := objects[key]
	if !ok {
		s.store.mu.RUnlock()
		if headOnly {
			w.WriteHeader(http.StatusNotFound)
		} else {
			writeS3Error(w, http.StatusNotFound, "NoSuchKey", "missing")
		}
		return
	}
	snapshot := *meta
	file, err := os.Open(s.store.dataPath(bucket, key))
	s.store.mu.RUnlock()
	if err != nil {
		if headOnly {
			w.WriteHeader(http.StatusNotFound)
		} else {
			writeS3Error(w, http.StatusNotFound, "NoSuchKey", "missing")
		}
		return
	}
	defer file.Close()

	if snapshot.ETag != "" {
		w.Header().Set("ETag", snapshot.ETag)
	}
	if snapshot.ContentType != "" {
		w.Header().Set("Content-Type", snapshot.ContentType)
	}
	for name, value := range snapshot.Metadata {
		w.Header().Set("x-amz-meta-"+name, value)
	}
	if headOnly {
		// ServeContent handles HEAD without writing the body.
		http.ServeContent(w, r, snapshot.Key, snapshot.Modified, file)
		return
	}
	http.ServeContent(w, r, snapshot.Key, snapshot.Modified, file)
}

func (s *server) deleteObject(w http.ResponseWriter, bucket, key string) {
	s.store.mu.Lock()
	if objects, ok := s.store.buckets[bucket]; ok {
		if meta, exists := objects[key]; exists {
			_ = os.Remove(s.store.metaPath(bucket, key))
			_ = os.Remove(s.store.dataPath(bucket, key))
			delete(objects, key)
			_ = meta
		}
	}
	s.store.mu.Unlock()
	w.WriteHeader(http.StatusNoContent)
}

type listBucketResult struct {
	XMLName               xml.Name      `xml:"ListBucketResult"`
	Xmlns                 string        `xml:"xmlns,attr"`
	Name                  string        `xml:"Name"`
	Prefix                string        `xml:"Prefix"`
	KeyCount              int           `xml:"KeyCount"`
	MaxKeys               int           `xml:"MaxKeys"`
	IsTruncated           bool          `xml:"IsTruncated"`
	NextContinuationToken string        `xml:"NextContinuationToken,omitempty"`
	Contents              []listContent `xml:"Contents"`
}

type listContent struct {
	Key          string `xml:"Key"`
	LastModified string `xml:"LastModified"`
	ETag         string `xml:"ETag"`
	Size         int64  `xml:"Size"`
	StorageClass string `xml:"StorageClass"`
}

func (s *server) listObjects(w http.ResponseWriter, r *http.Request, bucket string) {
	q := r.URL.Query()
	prefix := q.Get("prefix")
	maxKeys := 1000
	if raw := q.Get("max-keys"); raw != "" {
		if parsed, err := strconv.Atoi(raw); err == nil && parsed >= 0 {
			maxKeys = parsed
		}
	}
	if maxKeys > 1000 {
		maxKeys = 1000
	}

	startAfter := q.Get("start-after")
	if token := q.Get("continuation-token"); token != "" {
		if decoded, err := base64.RawURLEncoding.DecodeString(token); err == nil {
			startAfter = string(decoded)
		}
	}

	s.store.mu.RLock()
	objects, ok := s.store.buckets[bucket]
	if !ok {
		s.store.mu.RUnlock()
		writeS3Error(w, http.StatusNotFound, "NoSuchBucket", "bucket missing")
		return
	}
	keys := make([]string, 0, len(objects))
	for key := range objects {
		if strings.HasPrefix(key, prefix) && (startAfter == "" || key > startAfter) {
			keys = append(keys, key)
		}
	}
	sort.Strings(keys)
	if maxKeys == 0 {
		keys = nil
	}
	truncated := len(keys) > maxKeys
	if truncated {
		keys = keys[:maxKeys]
	}
	contents := make([]listContent, 0, len(keys))
	for _, key := range keys {
		meta := objects[key]
		contents = append(contents, listContent{
			Key:          key,
			LastModified: meta.Modified.UTC().Format("2006-01-02T15:04:05.000Z"),
			ETag:         meta.ETag,
			Size:         meta.Size,
			StorageClass: "STANDARD",
		})
	}
	nextToken := ""
	if truncated && len(keys) > 0 {
		nextToken = base64.RawURLEncoding.EncodeToString([]byte(keys[len(keys)-1]))
	}
	s.store.mu.RUnlock()

	result := listBucketResult{
		Xmlns:                 "http://s3.amazonaws.com/doc/2006-03-01/",
		Name:                  bucket,
		Prefix:                prefix,
		KeyCount:              len(contents),
		MaxKeys:               maxKeys,
		IsTruncated:           truncated,
		NextContinuationToken: nextToken,
		Contents:              contents,
	}
	writeXML(w, result)
}

func writeXML(w http.ResponseWriter, value any) {
	w.Header().Set("Content-Type", "application/xml")
	_ = xml.NewEncoder(w).Encode(value)
}

func writeS3Error(w http.ResponseWriter, status int, code, message string) {
	w.Header().Set("Content-Type", "application/xml")
	w.WriteHeader(status)
	_, _ = fmt.Fprintf(w, `<?xml version="1.0" encoding="UTF-8"?><Error><Code>%s</Code><Message>%s</Message><RequestId>req-local</RequestId></Error>`, code, message)
}

func main() {
	addr := flag.String("addr", ":9000", "HTTP listen address")
	dataDir := flag.String("data-dir", "/data", "Directory for objects and metadata")
	bucket := flag.String("bucket", "monofs", "Bucket to create on startup")
	flag.Parse()

	st, err := newStore(*dataDir, *bucket)
	if err != nil {
		log.Fatalf("init store: %v", err)
	}
	srv := &http.Server{
		Addr:              *addr,
		Handler:           &server{store: st},
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Printf("s3-emulator listening on %s (data=%s bucket=%s)", *addr, *dataDir, *bucket)
	if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatal(err)
	}
}
