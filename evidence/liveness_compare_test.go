package store_test

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"
	"time"

	"github.com/aoagents/agent-orchestrator/backend/internal/domain"
	"github.com/aoagents/agent-orchestrator/backend/internal/storage/sqlite/sqlitetest"
)

func livenessSQL(t *testing.T, file string) string {
	src, err := os.ReadFile(file)
	if err != nil {
		t.Fatal(err)
	}
	_, rest, ok := strings.Cut(string(src), "const selectConversationLivenessForSessions = `")
	if !ok {
		t.Fatal("query not found in " + file)
	}
	q, _, _ := strings.Cut(rest, "`\n")
	return q
}

func livenessRows(t *testing.T, db *sql.DB, q, ids string) map[string]string {
	rows, err := db.Query(q, ids)
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	out := map[string]string{}
	for rows.Next() {
		var id string
		var at any
		var running int
		if err := rows.Scan(&id, &at, &running); err != nil {
			t.Fatal(err)
		}
		if at == nil {
			at = ""
		}
		out[id] = fmt.Sprintf("%v running=%d", at, running)
	}
	return out
}

func TestZZLivenessCompare(t *testing.T) {
	ctx := context.Background()
	dir := t.TempDir()
	s := sqlitetest.MustOpenAt(t, dir)
	seedProject(t, s, "plan")
	db, err := sql.Open("sqlite", "file:"+filepath.Join(dir, "ao.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	db.SetMaxOpenConns(1)
	detail := func(event string) string {
		return `{"event":"` + event + `","command":"go test ./...","text":"` + strings.Repeat("x", 2000) + `"}`
	}
	const perChat = 5000
	var ids []domain.SessionID
	notes := map[string]string{}
	for c := 0; c < 14; c++ {
		rec := sampleRecord("plan")
		rec.Mode = domain.SessionModeChat
		session, err := s.CreateSession(ctx, rec)
		if err != nil {
			t.Fatal(err)
		}
		conv, err := s.CreateConversation(ctx, fmt.Sprintf("conv-%d", c), domain.ConversationScopeSession, "plan", session.ID, histClock)
		if err != nil {
			t.Fatal(err)
		}
		ids = append(ids, session.ID)
		n, messages, retries, running, note := perChat, 1000, 0, false, fmt.Sprintf("%d activities, 1000 messages", perChat)
		switch c {
		case 8:
			retries, note = 10, note+", newest 10 are retry notices"
		case 9:
			running, note = true, note+", one running command"
		case 10:
			n, messages, note = 0, 0, "empty chat"
		case 11:
			n, note = 0, "messages only"
		case 12:
			messages, note = 0, "activities only"
		case 13:
			n, messages, retries, note = 0, 0, 10, "retry notices only"
		}
		notes[string(session.ID)] = note
		tx, err := db.Begin()
		if err != nil {
			t.Fatal(err)
		}
		var branch string
		if err := tx.QueryRow(`SELECT active_branch_id FROM conversations WHERE id = ?`, conv.ID).Scan(&branch); err != nil {
			t.Fatal(err)
		}
		seq := 0
		act := func(kind, status, event string) {
			seq++
			at := histClock.Add(time.Duration(seq*1000+c*37) * time.Millisecond)
			if _, err := tx.Exec(`INSERT INTO conversation_activities (id, conversation_id, sequence, kind, status, detail_json, provider_item_id, created_at, updated_at, branch_id) VALUES (?,?,?,?,?,?,?,?,?,?)`,
				fmt.Sprintf("a-%d-%d", c, seq), conv.ID, seq, kind, status, detail(event), fmt.Sprintf("p-%d-%d", c, seq), at, at, branch); err != nil {
				t.Fatal(err)
			}
		}
		for i := 0; i < n; i++ {
			if messages > 0 && i%5 == 0 {
				seq++
				at := histClock.Add(time.Duration(seq*1000+c*37) * time.Millisecond)
				if _, err := tx.Exec(`INSERT INTO conversation_messages (id, conversation_id, sequence, role, origin, text, provider_item_id, created_at, updated_at, branch_id) VALUES (?,?,?,'assistant','provider','hello',?,?,?,?)`,
					fmt.Sprintf("m-%d-%d", c, seq), conv.ID, seq, fmt.Sprintf("pm-%d-%d", c, seq), at, at, branch); err != nil {
					t.Fatal(err)
				}
			}
			act("command", "completed", "tool")
		}
		if n == 0 {
			for i := 0; i < messages; i++ {
				seq++
				at := histClock.Add(time.Duration(seq*1000+c*37) * time.Millisecond)
				if _, err := tx.Exec(`INSERT INTO conversation_messages (id, conversation_id, sequence, role, origin, text, provider_item_id, created_at, updated_at, branch_id) VALUES (?,?,?,'assistant','provider','hello',?,?,?,?)`,
					fmt.Sprintf("m-%d-%d", c, seq), conv.ID, seq, fmt.Sprintf("pm-%d-%d", c, seq), at, at, branch); err != nil {
					t.Fatal(err)
				}
			}
		}
		if running {
			act("command", "running", "tool")
		}
		for i := 0; i < retries; i++ {
			act("system", "running", "provider.failure")
		}
		if err := tx.Commit(); err != nil {
			t.Fatal(err)
		}
	}
	encoded, _ := json.Marshal(ids)
	oldQ := livenessSQL(t, "/tmp/ao179-old-gen.txt")
	newQ := livenessSQL(t, "../gen/conversations.sql.go")
	fmt.Printf("14 synthetic chats, 2 kB of detail per activity\n")
	oldRows, newRows := livenessRows(t, db, oldQ, string(encoded)), livenessRows(t, db, newQ, string(encoded))
	for _, id := range ids {
		fmt.Printf("  %-8s %-62s old: %-44s new: %s\n", id, notes[string(id)], oldRows[string(id)], newRows[string(id)])
	}
	if !reflect.DeepEqual(oldRows, newRows) {
		t.Error("old and new query disagree")
	} else {
		fmt.Printf("same answer for all %d chats: yes\n", len(oldRows))
	}
	median := func(q, arg string, n int) time.Duration {
		var d []time.Duration
		for i := 0; i < n; i++ {
			at := time.Now()
			livenessRows(t, db, q, arg)
			d = append(d, time.Since(at))
		}
		sort.Slice(d, func(i, j int) bool { return d[i] < d[j] })
		return d[len(d)/2]
	}
	one, _ := json.Marshal(ids[:1])
	for _, c := range []struct{ what, arg string }{{"session list, 14 chats", string(encoded)}, {"one session, 5000 activities", string(one)}} {
		fmt.Printf("%-30s old median %-14v new median %v (31 runs each)\n", c.what, median(oldQ, c.arg, 31), median(newQ, c.arg, 31))
	}
	at := time.Now()
	if _, err := s.SelectConversationLivenessForSessions(ctx, ids); err != nil {
		t.Fatal(err)
	}
	fmt.Printf("store method, 14 chats, first call: %v\n", time.Since(at))
	for _, q := range []struct{ name, sql string }{{"old", oldQ}, {"new", newQ}} {
		rows, err := db.Query("EXPLAIN QUERY PLAN "+q.sql, string(encoded))
		if err != nil {
			t.Fatal(err)
		}
		fmt.Printf("query plan, %s:\n", q.name)
		for rows.Next() {
			var id, parent, unused int
			var d string
			_ = rows.Scan(&id, &parent, &unused, &d)
			fmt.Println("   ", d)
		}
		rows.Close()
	}
}
