package host

import (
	"bufio"
	"context"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"regexp"
	"time"

	"ade/server/internal/api"
	"golang.org/x/sys/unix"
)

// Missing procfs entries or an unavailable filesystem should not hide
// independent measurements. A null value is distinct from zero utilization.
type measurements struct {
	CPU         *float64 `json:"cpu_percent"`
	MemoryUsed  *uint64  `json:"memory_used_bytes"`
	MemoryTotal *uint64  `json:"memory_total_bytes"`
	DiskUsed    *uint64  `json:"disk_used_bytes"`
	DiskTotal   *uint64  `json:"disk_total_bytes"`
	Git         string   `json:"git_version"`
}

type ticks struct{ total, idle uint64 }

func cpuTicks() ticks {
	f, err := os.Open("/proc/stat")
	if err != nil {
		return ticks{}
	}
	defer f.Close()
	return readTicks(bufio.NewReader(f))
}

func readTicks(r io.Reader) ticks {
	// guest and guest_nice are already included in user and nice.
	var label string
	var user, nice, system, idle, wait, irq, softirq, steal uint64
	if _, err := fmt.Fscan(r, &label, &user, &nice, &system, &idle, &wait, &irq, &softirq, &steal); err != nil || label != "cpu" {
		return ticks{}
	}
	return ticks{user + nice + system + idle + wait + irq + softirq + steal, idle + wait}
}

func cpuPercent(a, b ticks) *float64 {
	if a.total == 0 || b.total <= a.total || b.idle < a.idle {
		return nil
	}
	total, idle := b.total-a.total, b.idle-a.idle
	if idle > total {
		return nil
	}
	percent := 100 * float64(total-idle) / float64(total)
	return &percent
}

func (m *measurements) memory(r io.Reader) {
	var total, available uint64
	var found bool
	lines := bufio.NewScanner(r)
	for lines.Scan() {
		var key, unit string
		var value uint64
		if _, err := fmt.Sscan(lines.Text(), &key, &value, &unit); err != nil || unit != "kB" {
			continue
		}
		switch key {
		case "MemTotal:":
			total = value * 1024
		case "MemAvailable:":
			available = value * 1024
			found = true
		}
		if total > 0 && found {
			if available <= total {
				used := total - available
				m.MemoryUsed, m.MemoryTotal = &used, &total
			}
			return
		}
	}
}

var gitRelease = regexp.MustCompile(`^git version ([0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6})\b`)

func gitVersion(ctx context.Context, bin string) string {
	ctx, cancel := context.WithTimeout(ctx, time.Second)
	defer cancel()
	// Only the configured executable is trusted. Never return raw stdout,
	// stderr, or a lookup error, even when a wrapper prints a private path.
	cmd := exec.CommandContext(ctx, bin, "--version")
	cmd.Dir = "/"
	cmd.Env = []string{"LC_ALL=C", "PATH=" + os.Getenv("PATH")}
	cmd.WaitDelay = 100 * time.Millisecond
	out, err := cmd.Output()
	if err == nil {
		if match := gitRelease.FindSubmatch(out); match != nil {
			return string(match[1])
		}
	}
	return ""
}

func diagnostics(c Config) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet {
			api.Error(w, 405, "method_not_allowed")
			return
		}
		ctx := r.Context()
		start := cpuTicks()
		timer := time.NewTimer(150 * time.Millisecond)
		defer timer.Stop()
		m := measurements{Git: gitVersion(ctx, c.Git)}
		if f, err := os.Open("/proc/meminfo"); err == nil {
			m.memory(f)
			f.Close()
		}
		var stat unix.Statfs_t
		if unix.Statfs(c.State, &stat) == nil && stat.Bsize > 0 && stat.Blocks > 0 && stat.Bfree <= stat.Blocks {
			total := stat.Blocks * uint64(stat.Bsize)
			used := (stat.Blocks - stat.Bfree) * uint64(stat.Bsize)
			m.DiskUsed, m.DiskTotal = &used, &total
		}
		select {
		case <-ctx.Done():
			return
		case <-timer.C:
			m.CPU = cpuPercent(start, cpuTicks())
			api.JSON(w, 200, m)
		}
	}
}
