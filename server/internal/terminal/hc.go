// Package terminal exposes registered ADE terminals from a private herdr-core.
package terminal

import (
	"bufio"
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"net"
	"regexp"
	"slices"
	"sync"
	"time"
)

type object = map[string]any

const (
	dataFrame byte = iota
	creditFrame
	closeFrame
	resizeFrame
	focusFrame
	factsFrame
	automaticFrame
	sizeFrame
)
const maxPayload = 16 << 20

var le = binary.LittleEndian
var paintEnd = regexp.MustCompile("\x1b\\[\\?9001[hl]")
var errProtocol = errors.New("invalid core response")

type problem struct {
	status int
	reason string
}

func (p problem) Error() string { return p.reason }

type frame struct {
	channel uint32
	kind    byte
	data    []byte
}
type hello struct {
	Generation int
	Framed     bool
	Features   []string
	Version    string
}
type core struct {
	net.Conn
	reader *bufio.Reader
	hello
	stop   func() bool
	sent   int
	writes sync.Mutex
	early  []frame
}

// A control connection runs sequential RPCs. A long-lived attachment owns
// its connection exclusively, so a slow browser cannot stall another viewer.
// Losing a reply never causes a second invocation.
func dial(ctx context.Context, path string) (*core, error) {
	d := net.Dialer{Timeout: 8 * time.Second}
	conn, err := d.DialContext(ctx, "unix", path)
	if err != nil {
		return nil, err
	}
	c := &core{Conn: conn, reader: bufio.NewReaderSize(conn, 65536)}
	c.stop = context.AfterFunc(ctx, func() { conn.Close() })
	conn.SetDeadline(time.Now().Add(8 * time.Second))
	b, _ := json.Marshal(object{"jsonrpc": "2.0", "id": 0, "method": "hello", "params": object{"generation": 1, "framed": true}})
	if _, err = conn.Write(append(b, '\n')); err == nil {
		var line []byte
		if line, err = c.reader.ReadSlice('\n'); err == nil {
			err = decodeReply(line, 0, &c.hello)
		}
	}
	if err == nil && (!c.Framed || c.Generation != 1) {
		err = problem{409, "incompatible"}
	}
	if err != nil {
		c.Close()
		return nil, err
	}
	conn.SetDeadline(time.Time{})
	return c, nil
}
func (c *core) Close() error { c.stop(); return c.Conn.Close() }
func decodeReply(b []byte, id int, out any) error {
	var m struct {
		ID     *int
		Result json.RawMessage
		Error  *struct{ Data struct{ Kind string } }
	}
	if json.Unmarshal(b, &m) != nil || m.ID == nil || *m.ID != id {
		return errProtocol
	}
	if m.Error != nil {
		kind := m.Error.Data.Kind
		if kind == "" {
			kind = "internal"
		}
		return problem{409, kind}
	}
	if len(m.Result) == 0 || m.Result[0] != '{' {
		return errProtocol
	}
	if out == nil {
		return nil
	}
	return json.Unmarshal(m.Result, out)
}
func (c *core) send(id uint32, kind byte, b []byte) error {
	if len(b) > maxPayload {
		return errProtocol
	}
	c.writes.Lock()
	defer c.writes.Unlock()
	var h [9]byte
	le.PutUint32(h[:], id)
	h[4] = kind
	le.PutUint32(h[5:], uint32(len(b)))
	vec := net.Buffers{h[:], b}
	c.SetWriteDeadline(time.Now().Add(10 * time.Second))
	_, err := vec.WriteTo(c.Conn)
	return err
}
func (c *core) read() (frame, error) {
	var h [9]byte
	if _, err := io.ReadFull(c.reader, h[:]); err != nil {
		return frame{}, err
	}
	size := le.Uint32(h[5:])
	if size > maxPayload {
		return frame{}, errProtocol
	}
	f := frame{le.Uint32(h[:]), h[4], make([]byte, size)}
	_, err := io.ReadFull(c.reader, f.data)
	return f, err
}
func (c *core) call(method string, params object, out any) error {
	c.sent++
	b, err := json.Marshal(object{"jsonrpc": "2.0", "id": c.sent, "method": method, "params": params})
	if err != nil {
		return err
	}
	if err = c.send(0, dataFrame, b); err != nil {
		return err
	}
	c.SetReadDeadline(time.Now().Add(10 * time.Second))
	defer c.SetReadDeadline(time.Time{})
	// Subscription data can precede its channel assignment in the RPC reply.
	for buffered := 0; buffered <= maxPayload; {
		f, err := c.read()
		if err != nil {
			return err
		}
		if f.channel == 0 {
			return decodeReply(f.data, c.sent, out)
		}
		if method != "events.subscribe" && method != "terminal.attach" {
			return errProtocol
		}
		c.early = append(c.early, f)
		buffered += len(f.data) + 32
	}
	return errProtocol
}

type grid struct {
	Cols int
	Rows int
}

func (g grid) bytes() []byte {
	return le.AppendUint16(le.AppendUint16(nil, uint16(g.Cols)), uint16(g.Rows))
}

type channelInfo struct {
	Channel       uint32
	Terminal      record
	SizeControl   bool `json:"size_control"`
	Notifications bool `json:"resize_notifications"`
	Automatic     bool `json:"automatic_input"`
}
type stream struct {
	*core
	channelInfo
	credit uint32
	batch  bool
}

func (c *core) open(method string, params object) (*stream, error) {
	s := &stream{core: c}
	if err := c.call(method, params, &s.channelInfo); err != nil {
		return nil, err
	}
	if s.Channel == 0 {
		return nil, errProtocol
	}
	return s, nil
}
func (c *core) attach(addr, id string, g grid, observe bool, history int) (*stream, error) {
	ordered := observe && history > 0 && slices.Contains(c.Features, "size_control")
	p := object{"terminal": addr, "cols": g.Cols, "rows": g.Rows, "observe": observe, "resize_notifications": observe && slices.Contains(c.Features, "resize_notifications"), "history": history, "resumed": !observe}
	if ordered {
		p["size_control"] = true
	}
	s, err := c.open("terminal.attach", p)
	if err != nil {
		return nil, err
	}
	if s.Terminal.Address != addr || s.Terminal.id() != id {
		return nil, problem{409, "not_found"}
	}
	s.SizeControl = s.SizeControl && ordered
	s.Automatic = s.Automatic && slices.Contains(c.Features, "automatic_input")
	if observe && history > 0 && !s.Notifications && !s.SizeControl {
		return nil, problem{409, "incompatible"}
	}
	return s, nil
}
func (s *stream) write(kind byte, b []byte) error { return s.send(s.Channel, kind, b) }
func (s *stream) next() (frame, error) {
	// Return credit only once the previous frame has reached its consumer.
	if s.credit > 0 {
		if err := s.write(creditFrame, le.AppendUint32(nil, s.credit)); err != nil {
			return frame{}, err
		}
		s.credit = 0
	}
	for {
		var f frame
		var err error
		if len(s.early) > 0 {
			f = s.early[0]
			s.early = s.early[1:]
		} else {
			f, err = s.read()
		}
		if err != nil {
			return frame{}, err
		}
		if f.channel != s.Channel {
			return frame{}, errProtocol
		}
		switch f.kind {
		case dataFrame:
			// Coalesce only complete DATA frames already buffered. Leave
			// the next resize, exit or partial frame in place. Never add a timer.
			for s.batch && len(s.early) == 0 && s.reader.Buffered() >= 9 {
				header, _ := s.reader.Peek(9)
				n := int(le.Uint32(header[5:]))
				if le.Uint32(header) != s.Channel || header[4] != dataFrame || n+9 > s.reader.Buffered() || n+len(f.data) > 65536 {
					break
				}
				chunk, _ := s.reader.Peek(9 + n)
				f.data = append(f.data, chunk[9:]...)
				s.reader.Discard(9 + n)
			}
			s.credit = uint32(len(f.data))
		case closeFrame:
		case sizeFrame:
			if !s.SizeControl {
				continue
			}
			if len(f.data) != 5 {
				return frame{}, errProtocol
			}
		case resizeFrame:
			if s.SizeControl {
				continue
			}
			if len(f.data) != 4 {
				return frame{}, errProtocol
			}
		default:
			continue
		}
		return f, nil
	}
}
func (p problem) StatusCode() int { return p.status }
