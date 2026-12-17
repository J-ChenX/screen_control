package g0bridge

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"os/exec"
	"strings"
	"sync"
	"time"

	"screencontrol.local/screen-control/internal/g0files"
)

type directRequest struct {
	Source         string               `json:"source"`
	Destination    string               `json:"destination"`
	SourceDir      string               `json:"sourceDir"`
	DestinationDir string               `json:"destinationDir"`
	Items          []g0files.DirectItem `json:"items"`
}
type directStatus struct {
	State     string `json:"state"`
	Completed int    `json:"completed"`
	Name      string `json:"name,omitempty"`
	Bytes     int64  `json:"bytes"`
	Total     int64  `json:"total"`
	Message   string `json:"message,omitempty"`
}
type directJob struct {
	owner  string
	cancel context.CancelFunc
	mu     sync.Mutex
	status directStatus
}
type directEndpoint struct {
	cmd    *exec.Cmd
	input  io.WriteCloser
	output *bufio.Scanner
	cancel context.CancelFunc
}

func openDirectEndpoint(ctx context.Context, target, id string) (*directEndpoint, error) {
	cmdline := `exec "$HOME/.local/lib/screen-control-direct/current/screen-control-direct"`
	if id == "jiang-chenx" {
		cmdline = `"%USERPROFILE%\.local\lib\screen-control-direct\current\screen-control-direct.exe"`
	}
	ctx, cancel := context.WithCancel(ctx)
	// 首先通过 EOF 让接收端删除暂存目录。失联时由 SSH keepalive 收尾。
	cmd := exec.CommandContext(ctx, "ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ClearAllForwardings=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=2", "--", target, cmdline)
	input, err := cmd.StdinPipe()
	if err != nil {
		cancel()
		return nil, err
	}
	cmd.Cancel = input.Close
	cmd.WaitDelay = 3 * time.Second
	output, err := cmd.StdoutPipe()
	if err != nil {
		cancel()
		input.Close()
		return nil, err
	}
	if err = cmd.Start(); err != nil {
		cancel()
		input.Close()
		output.Close()
		return nil, err
	}
	scanner := bufio.NewScanner(output)
	scanner.Buffer(make([]byte, 4096), 16384)
	return &directEndpoint{cmd, input, scanner, cancel}, nil
}
func (p *directEndpoint) close() {
	_ = p.input.Close()
	timer := time.AfterFunc(3*time.Second, p.cancel)
	_ = p.cmd.Wait()
	timer.Stop()
	p.cancel()
}
func (p *directEndpoint) next() (g0files.DirectEvent, error) {
	var e g0files.DirectEvent
	if !p.output.Scan() || json.Unmarshal(p.output.Bytes(), &e) != nil {
		return e, errors.New("设备文件进程未返回有效状态，请检查普通用户 SSH 和传输组件")
	}
	if e.State == "error" {
		return e, errors.New(e.Message)
	}
	return e, nil
}
func (j *directJob) transfer(ctx context.Context, targets map[string]string, r directRequest, item g0files.DirectItem) error {
	dest, err := openDirectEndpoint(ctx, targets[r.Destination], r.Destination)
	if err != nil {
		return err
	}
	defer dest.close()
	if err = json.NewEncoder(dest.input).Encode(g0files.DirectCommand{Mode: "receive", Directory: r.DestinationDir, DirectItem: item}); err != nil {
		return err
	}
	stage, err := dest.next()
	if err != nil {
		return err
	}
	if stage.State != "ready" {
		return errors.New("目标目录未就绪")
	}
	src, err := openDirectEndpoint(ctx, targets[r.Source], r.Source)
	if err != nil {
		return err
	}
	defer src.close()
	if err = json.NewEncoder(src.input).Encode(g0files.DirectCommand{Mode: "send", Directory: r.SourceDir, Peer: r.Destination, Stage: stage.Stage, DirectItem: item}); err != nil {
		return err
	}
	for {
		event, err := src.next()
		if err != nil {
			return err
		}
		if event.State == "sending" {
			j.mu.Lock()
			j.status.Bytes = event.Bytes
			j.status.Total = event.Total
			j.mu.Unlock()
			continue
		}
		if event.State != "sent" {
			return errors.New("源设备未确认完成")
		}
		if err = ctx.Err(); err != nil {
			return err
		}
		if err = json.NewEncoder(dest.input).Encode(event); err != nil {
			return err
		}
		result, err := dest.next()
		if err != nil {
			return err
		}
		if result.State != "committed" || event.SHA256 != result.SHA256 || event.Bytes != result.Bytes {
			return errors.New("未确认目标文件校验结果")
		}
		return nil
	}
}
func (s *Server) registerDirectFiles(root *http.ServeMux) {
	targets := map[string]string{}
	for _, pair := range strings.Split(os.Getenv("SCREEN_CONTROL_FILE_SSH_TARGETS"), ",") {
		id, target, ok := strings.Cut(strings.TrimSpace(pair), "=")
		if ok && remoteTargetDeviceID(id) && fileTargetPattern.MatchString(target) {
			targets[id] = target
		}
	}
	var jobs sync.Map
	slots := make(chan struct{}, 4)
	mux := http.NewServeMux()
	mux.HandleFunc("POST /api/v1/file-copies", func(w http.ResponseWriter, r *http.Request) {
		source, ok := s.resolveDevice(w, r, requestID())
		if !ok {
			return
		}
		var req directRequest
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 64<<10))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&req); err != nil || len(req.Items) == 0 || len(req.Items) > 256 || req.Source == req.Destination || targets[req.Source] == "" || targets[req.Destination] == "" {
			http.Error(w, "设备或文件选择无效", 400)
			return
		}
		for _, i := range req.Items {
			if i.Name == "" || i.Name == "." || i.Name == ".." || strings.ContainsAny(i.Name, "/\\\x00") {
				http.Error(w, "文件名无效", 400)
				return
			}
		}
		select {
		case slots <- struct{}{}:
		default:
			http.Error(w, "正在执行的复制任务过多", 429)
			return
		}
		id := "copy_" + randomHex(16)
		ctx, cancel := context.WithCancel(context.Background())
		job := &directJob{owner: sessionOwner(r, source), cancel: cancel, status: directStatus{State: "running"}}
		jobs.Store(id, job)
		go func() {
			defer func() { cancel(); <-slots; time.AfterFunc(10*time.Minute, func() { jobs.Delete(id) }) }()
			for _, item := range req.Items {
				job.mu.Lock()
				job.status.Name = item.Name
				job.status.Bytes = 0
				job.status.Total = 0
				job.mu.Unlock()
				err := job.transfer(ctx, targets, req, item)
				job.mu.Lock()
				if err != nil {
					job.status.State = "error"
					job.status.Message = err.Error()
					if ctx.Err() != nil {
						job.status.Message = "任务已停止，请刷新目标目录核对最后一个项目"
					}
					job.mu.Unlock()
					return
				}
				job.status.Completed++
				job.mu.Unlock()
			}
			job.mu.Lock()
			job.status.State = "done"
			job.mu.Unlock()
		}()
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusAccepted)
		_ = json.NewEncoder(w).Encode(map[string]string{"id": id})
	})
	handle := func(w http.ResponseWriter, r *http.Request) {
		source, ok := s.resolveDevice(w, r, requestID())
		if !ok {
			return
		}
		value, ok := jobs.Load(r.PathValue("id"))
		if !ok || value.(*directJob).owner != sessionOwner(r, source) {
			http.Error(w, "任务不存在或已过期", 404)
			return
		}
		job := value.(*directJob)
		if r.Method == http.MethodDelete {
			job.cancel()
		}
		job.mu.Lock()
		defer job.mu.Unlock()
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(job.status)
	}
	mux.HandleFunc("GET /api/v1/file-copies/{id}", handle)
	mux.HandleFunc("DELETE /api/v1/file-copies/{id}", handle)
	root.Handle("/api/v1/file-copies", s.withHeaders(mux))
	root.Handle("/api/v1/file-copies/", s.withHeaders(mux))
}
