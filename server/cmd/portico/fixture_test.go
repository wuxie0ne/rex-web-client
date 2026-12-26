package main

import (
	"context"
	"encoding/binary"
	"fmt"
	"io"
	"net"
	"os"
	"testing"
)

// The browser's TLS pairing fixture uses an isolated CA and a reserved DNS
// name. Keep test-only name resolution out of the installed gateway and
// retain the real hostname and certificate checks in the HTTPS transport.
func TestMain(m *testing.M) {
	if len(os.Args) < 2 || os.Args[1] != "serve" {
		os.Exit(m.Run())
	}
	net.DefaultResolver = &net.Resolver{PreferGo: true, Dial: fixtureDNS}
	if err := run(os.Args[1:]); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

// net.Pipe carries a length-prefixed DNS query. Reply to A with loopback,
// and to AAAA with no records. No name ever reaches an external resolver.
func fixtureDNS(context.Context, string, string) (net.Conn, error) {
	client, server := net.Pipe()
	go func() {
		defer server.Close()
		var n uint16
		if binary.Read(server, binary.BigEndian, &n) != nil {
			return
		}
		const name = "\x07portico\x03lab\x04test\x00"
		const end = 12 + len(name)
		q := make([]byte, n)
		if _, err := io.ReadFull(server, q); err != nil || len(q) < end+4 || string(q[12:end]) != name {
			return
		}
		msg := append(q[:2], 0x81, 0x80, 0, 1, 0, 0, 0, 0, 0, 0)
		msg = append(msg, q[12:end+4]...)
		if binary.BigEndian.Uint16(q[end:]) == 1 {
			msg[7] = 1
			msg = append(msg, 0xc0, 12, 0, 1, 0, 1, 0, 0, 0, 1, 0, 4, 127, 0, 0, 1)
		}
		_, _ = server.Write(append(binary.BigEndian.AppendUint16(nil, uint16(len(msg))), msg...))
	}()
	return client, nil
}
