package main

import (
	"bytes"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func newTestServer(t *testing.T) *httptest.Server {
	t.Helper()
	st, err := newStore(t.TempDir(), "monofs")
	if err != nil {
		t.Fatalf("newStore: %v", err)
	}
	srv := httptest.NewServer(&server{store: st})
	t.Cleanup(srv.Close)
	return srv
}

func TestObjectLifecycleAndListing(t *testing.T) {
	srv := newTestServer(t)
	client := srv.Client()

	put, err := http.NewRequest(http.MethodPut, srv.URL+"/monofs/a/b.txt", strings.NewReader("hello"))
	if err != nil {
		t.Fatal(err)
	}
	put.Header.Set("If-None-Match", "*")
	put.Header.Set("x-amz-meta-sha256", "abc")
	resp, err := client.Do(put)
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("first PUT status=%d", resp.StatusCode)
	}
	etag := resp.Header.Get("ETag")
	if etag == "" {
		t.Fatal("PUT returned no ETag")
	}

	// If-None-Match: * must reject an existing key.
	putAgain, _ := http.NewRequest(http.MethodPut, srv.URL+"/monofs/a/b.txt", strings.NewReader("other"))
	putAgain.Header.Set("If-None-Match", "*")
	resp, err = client.Do(putAgain)
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusPreconditionFailed {
		t.Fatalf("duplicate create status=%d, want 412", resp.StatusCode)
	}

	// A stale If-Match must conflict; the current ETag must succeed.
	update, _ := http.NewRequest(http.MethodPut, srv.URL+"/monofs/a/b.txt", strings.NewReader("world"))
	update.Header.Set("If-Match", `"stale"`)
	resp, err = client.Do(update)
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusPreconditionFailed {
		t.Fatalf("stale If-Match status=%d, want 412", resp.StatusCode)
	}

	update, _ = http.NewRequest(http.MethodPut, srv.URL+"/monofs/a/b.txt", strings.NewReader("world"))
	update.Header.Set("If-Match", etag)
	update.Header.Set("x-amz-meta-sha256", "def")
	resp, err = client.Do(update)
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("conditional PUT status=%d", resp.StatusCode)
	}

	get, err := client.Get(srv.URL + "/monofs/a/b.txt")
	if err != nil {
		t.Fatal(err)
	}
	body, _ := io.ReadAll(get.Body)
	get.Body.Close()
	if string(body) != "world" {
		t.Fatalf("GET body=%q", body)
	}
	if got := get.Header.Get("x-amz-meta-sha256"); got != "def" {
		t.Fatalf("GET metadata sha256=%q", got)
	}

	head, err := client.Head(srv.URL + "/monofs/a/b.txt")
	if err != nil {
		t.Fatal(err)
	}
	head.Body.Close()
	if head.StatusCode != http.StatusOK || head.Header.Get("ETag") == "" {
		t.Fatalf("HEAD status=%d etag=%q", head.StatusCode, head.Header.Get("ETag"))
	}

	list, err := client.Get(srv.URL + "/monofs?list-type=2&prefix=a/")
	if err != nil {
		t.Fatal(err)
	}
	listBody, _ := io.ReadAll(list.Body)
	list.Body.Close()
	if !bytes.Contains(listBody, []byte("<Key>a/b.txt</Key>")) {
		t.Fatalf("ListObjectsV2 missing key: %s", listBody)
	}

	del, _ := http.NewRequest(http.MethodDelete, srv.URL+"/monofs/a/b.txt", nil)
	resp, err = client.Do(del)
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusNoContent {
		t.Fatalf("DELETE status=%d", resp.StatusCode)
	}
	missing, err := client.Get(srv.URL + "/monofs/a/b.txt")
	if err != nil {
		t.Fatal(err)
	}
	missing.Body.Close()
	if missing.StatusCode != http.StatusNotFound {
		t.Fatalf("GET after delete status=%d", missing.StatusCode)
	}
}

func TestPersistenceAcrossRestart(t *testing.T) {
	root := t.TempDir()
	st, err := newStore(root, "monofs")
	if err != nil {
		t.Fatal(err)
	}
	srv := httptest.NewServer(&server{store: st})
	put, _ := http.NewRequest(http.MethodPut, srv.URL+"/monofs/persist/pack", strings.NewReader("data"))
	resp, err := srv.Client().Do(put)
	if err != nil {
		t.Fatal(err)
	}
	resp.Body.Close()
	srv.Close()

	st2, err := newStore(root, "monofs")
	if err != nil {
		t.Fatal(err)
	}
	srv2 := httptest.NewServer(&server{store: st2})
	defer srv2.Close()
	get, err := srv2.Client().Get(srv2.URL + "/monofs/persist/pack")
	if err != nil {
		t.Fatal(err)
	}
	body, _ := io.ReadAll(get.Body)
	get.Body.Close()
	if get.StatusCode != http.StatusOK || string(body) != "data" {
		t.Fatalf("after restart status=%d body=%q", get.StatusCode, body)
	}
}
