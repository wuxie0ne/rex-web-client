package web

import (
	"context"
	"encoding/json"
	"errors"
	"net"
	"net/netip"
	"os/exec"
	"regexp"
	"strings"
	"time"

	"ade/server/internal/access"
)

// Only concrete, lowercase HTTPS origins can be persisted or dialed. The
// execution server normalizes the default port in exactly the same way.
func hostOrigin(raw string) (string, error) {
	origin, err := access.Origin(raw)
	if err != nil || strings.ContainsAny(raw, "[]") || (origin != raw && origin+":443" != raw) {
		return "", errors.New("invalid HTTPS origin")
	}
	return origin, nil
}

type targetRule struct{ prefix, suffix string }
type pairTargets []targetRule

var wildcardPrefix = regexp.MustCompile(`^https://[a-z0-9-]*$`)

func parseTargets(rules []string) (pairTargets, error) {
	if rules == nil {
		return nil, nil
	}
	targets := make(pairTargets, 0, len(rules))
	for _, rule := range rules {
		if strings.HasPrefix(rule, "*.") {
			rule = "https://" + rule
		}
		prefix, suffix, wild := strings.Cut(rule, "*")
		sample := rule
		if wild {
			if !wildcardPrefix.MatchString(prefix) || !strings.HasPrefix(suffix, ".") || strings.Count(suffix, ".") < 2 {
				return nil, errors.New("invalid ade_pair_targets wildcard")
			}
			sample = prefix + "x" + suffix
		}
		if _, err := hostOrigin(sample); err != nil {
			return nil, err
		}
		if wild {
			suffix = strings.TrimSuffix(suffix, ":443")
		} else {
			prefix = strings.TrimSuffix(prefix, ":443")
		}
		targets = append(targets, targetRule{prefix, suffix})
	}
	return targets, nil
}

func (rules pairTargets) accepts(origin string) bool {
	for _, rule := range rules {
		if rule.suffix == "" {
			if origin == rule.prefix {
				return true
			}
			continue
		}
		left, ok := strings.CutPrefix(origin, rule.prefix)
		value, end := strings.CutSuffix(left, rule.suffix)
		if ok && end && value != "" && !strings.Contains(value, ".") {
			return true
		}
	}
	return false
}

type tailPeer struct {
	DNSName      string
	TailscaleIPs []string
}

func (p tailPeer) name() string { return strings.TrimRight(strings.ToLower(p.DNSName), ".") }

var errPeers = errors.New("Tailscale peer list unavailable")

func tailPeers(ctx context.Context) (map[string]tailPeer, error) {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	b, err := exec.CommandContext(ctx, "tailscale", "status", "--json").Output()
	var status struct {
		BackendState string
		Peer         map[string]tailPeer
	}
	if err != nil || json.Unmarshal(b, &status) != nil || status.BackendState != "Running" {
		return nil, errPeers
	}
	return status.Peer, nil
}

var shortPeer = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{0,62}$`)

func resolveTarget(ctx context.Context, value string, rules pairTargets) (string, error) {
	value = strings.TrimSuffix(strings.ToLower(strings.TrimSpace(value)), "/")
	if strings.HasPrefix(value, "https://") {
		return hostOrigin(value)
	}
	if rules == nil && shortPeer.MatchString(value) {
		peers, err := tailPeers(ctx)
		if err != nil {
			return "", err
		}
		var match string
		for _, peer := range peers {
			name := peer.name()
			if strings.HasPrefix(name, value+".") && strings.HasSuffix(name, ".ts.net") {
				if _, err := hostOrigin("https://" + name + ":8443"); err != nil {
					continue
				}
				if match != "" {
					return "", errors.New("ambiguous Tailscale name")
				}
				match = name
			}
		}
		value = match
	}
	if strings.HasSuffix(value, ".ts.net") {
		return hostOrigin("https://" + value + ":8443")
	}
	return "", errors.New("expected HTTPS origin or exact Tailscale peer")
}

func isTailPeer(ctx context.Context, origin string) (bool, error) {
	peers, err := tailPeers(ctx)
	for _, p := range peers {
		name := p.name()
		if strings.HasSuffix(name, ".ts.net") && origin == "https://"+name+":8443" {
			return true, nil
		}
	}
	return false, err
}

var (
	tailV4 = netip.MustParsePrefix("100.64.0.0/10")
	tailV6 = netip.MustParsePrefix("fd7a:115c:a1e0::/48")
)

// Fall back only when system DNS cannot resolve an exact Tailscale peer.
// The transport still uses the original name for TLS verification.
func dialPeer(ctx context.Context, network, address string) (net.Conn, error) {
	var d net.Dialer
	conn, err := d.DialContext(ctx, network, address)
	name, port, _ := net.SplitHostPort(address)
	var dns *net.DNSError
	if err == nil || !errors.As(err, &dns) || !strings.HasSuffix(name, ".ts.net") {
		return conn, err
	}
	peers, listErr := tailPeers(ctx)
	if listErr != nil {
		return nil, err
	}
	for _, ip := range peerIPs(peers, name) {
		conn, err = d.DialContext(ctx, network, net.JoinHostPort(ip.String(), port))
		if err == nil {
			return conn, nil
		}
	}
	return nil, err
}

func peerIPs(peers map[string]tailPeer, name string) []netip.Addr {
	var ips []netip.Addr
	found := false
	for _, p := range peers {
		if p.name() != name {
			continue
		}
		if found {
			return nil
		}
		found = true
		for _, value := range p.TailscaleIPs {
			ip, err := netip.ParseAddr(value)
			if err == nil && (tailV4.Contains(ip) || tailV6.Contains(ip)) {
				ips = append(ips, ip)
			}
		}
	}
	return ips
}
