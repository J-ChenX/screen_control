// 此文件与已有的普通用户文件进程共用目录和归档规则。
package g0files

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/user"
	"path/filepath"
	"runtime"
	"strings"
	"time"
)

type DirectItem struct {
	Name      string `json:"name"`
	Folder    bool   `json:"folder"`
	Overwrite bool   `json:"overwrite"`
}
type DirectCommand struct {
	Mode      string `json:"mode"`
	Directory string `json:"directory"`
	Peer      string `json:"peer,omitempty"`
	Stage     string `json:"stage,omitempty"`
	DirectItem
}
type DirectEvent struct {
	State   string `json:"state"`
	Stage   string `json:"stage,omitempty"`
	Bytes   int64  `json:"bytes"`
	Total   int64  `json:"total"`
	SHA256  string `json:"sha256,omitempty"`
	Message string `json:"message,omitempty"`
}

func RunDirect() error {
	account, err := user.Current()
	if err != nil || os.Geteuid() == 0 || account.Uid == "0" || account.Uid == "S-1-5-18" || account.Uid == "S-1-5-19" || account.Uid == "S-1-5-20" {
		return errors.New("需要普通登录账号")
	}
	in := bufio.NewScanner(os.Stdin)
	if !in.Scan() {
		return errors.New("未收到任务")
	}
	var c DirectCommand
	if err = json.Unmarshal(in.Bytes(), &c); err != nil {
		return err
	}
	if !validName(c.Name) || (runtime.GOOS == "windows" && (!filepath.IsLocal(c.Name) || strings.Contains(c.Name, ":"))) {
		return errors.New("文件名无效")
	}
	dir, err := nativePath(c.Directory)
	if err != nil {
		return err
	}
	if runtime.GOOS == "windows" && strings.HasPrefix(dir, `\\`) {
		return errors.New("请选择本机磁盘")
	}
	path := filepath.Join(dir, c.Name)
	emit := json.NewEncoder(os.Stdout).Encode
	switch c.Mode {
	case "receive":
		return directReceive(c, path, in, emit)
	case "send":
		ctx, cancel := context.WithCancel(context.Background())
		defer cancel()
		go func() { in.Scan(); cancel() }()
		return directSend(ctx, c, path, emit)
	}
	return errors.New("未知的传输操作")
}

func directReceive(c DirectCommand, dest string, in *bufio.Scanner, emit func(any) error) error {
	previous, err := os.Lstat(dest)
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	if previous != nil {
		if !c.Overwrite || c.Folder || !previous.Mode().IsRegular() {
			return errors.New("目标已有同名项目，请确认覆盖文件或更换目录")
		}
		check, err := os.OpenFile(dest, os.O_WRONLY, 0)
		if err != nil {
			return err
		}
		check.Close()
	}
	// 私有暂存目录与最终文件位于同一文件系统，关闭控制通道会清理未提交内容。
	stage, err := os.MkdirTemp(filepath.Dir(dest), ".screen-control-direct-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(stage)
	payload := filepath.Join(stage, "payload")
	remote := filepath.ToSlash(payload)
	if runtime.GOOS == "windows" {
		remote = "/" + remote
	}
	if err = emit(DirectEvent{State: "ready", Stage: remote}); err != nil {
		return err
	}
	if !in.Scan() {
		return errors.New("任务已结束，已清理临时文件")
	}
	var sent DirectEvent
	if err = json.Unmarshal(in.Bytes(), &sent); err != nil || sent.State != "sent" || len(sent.SHA256) != 64 {
		return errors.New("未收到完整的传输回执")
	}
	f, err := os.OpenFile(payload, os.O_RDWR, 0)
	if err != nil {
		return err
	}
	hash := sha256.New()
	n, err := io.Copy(hash, f)
	// 与普通上传一致，新文件只允许当前用户读写；替换目标时保留原权限。
	mode := os.FileMode(0600)
	if previous != nil {
		mode = previous.Mode().Perm()
	}
	if err == nil {
		err = f.Chmod(mode)
	}
	if err == nil {
		err = f.Sync()
	}
	if closeErr := f.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return err
	}
	if n != sent.Bytes || hex.EncodeToString(hash.Sum(nil)) != sent.SHA256 {
		return errors.New("目标内容 SHA-256 校验失败")
	}
	switch {
	case c.Folder:
		folder := filepath.Join(stage, "folder")
		if err = unpackFolder(payload, folder); err == nil {
			err = publishNew(folder, dest)
		}
	case previous == nil:
		// 原子地发布新文件，传输期间出现同名文件时保留该文件。
		err = publishNew(payload, dest)
	default:
		current, e := os.Lstat(dest)
		if e != nil || !os.SameFile(previous, current) || previous.Size() != current.Size() || !previous.ModTime().Equal(current.ModTime()) {
			return errors.New("传输期间目标文件已变化")
		}
		err = os.Rename(payload, dest)
	}
	if err != nil {
		return err
	}
	return emit(DirectEvent{State: "committed", Bytes: n, SHA256: sent.SHA256})
}

type directReader struct {
	io.Reader
	done, total int64
	last        time.Time
	emit        func(any) error
}

func (r *directReader) Read(p []byte) (int, error) {
	n, err := r.Reader.Read(p)
	r.done += int64(n)
	if time.Since(r.last) >= time.Second {
		r.last = time.Now()
		if e := r.emit(DirectEvent{State: "sending", Bytes: r.done, Total: r.total}); e != nil {
			return n, e
		}
	}
	return n, err
}

func directSend(ctx context.Context, c DirectCommand, path string, emit func(any) error) error {
	switch c.Peer {
	case "lerrem", "jiang-chenx", "nix", "echova":
	default:
		return errors.New("目标设备未登记")
	}
	if !strings.HasPrefix(c.Stage, "/") || !strings.HasPrefix(filepath.Base(filepath.Dir(c.Stage)), ".screen-control-direct-") || filepath.Base(c.Stage) != "payload" {
		return errors.New("接收端暂存路径无效")
	}
	info, err := os.Lstat(path)
	if err != nil {
		return err
	}
	var f *os.File
	if c.Folder {
		f, err = packFolder(path, func() error { return ctx.Err() })
	} else if info.Mode().IsRegular() {
		f, err = os.Open(path)
	} else {
		return errors.New("请选择普通文件或目录")
	}
	if err != nil {
		return err
	}
	if c.Folder {
		defer os.Remove(f.Name())
	}
	defer f.Close()
	current, err := f.Stat()
	if err != nil {
		return err
	}
	if !c.Folder && !os.SameFile(info, current) {
		return errors.New("来源文件已变化")
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	root := filepath.Dir(exe)
	binary := "rclone"
	if runtime.GOOS == "windows" {
		binary += ".exe"
	}
	hash := sha256.New()
	reader := &directReader{Reader: io.TeeReader(f, hash), total: current.Size(), emit: emit}
	cmd := exec.CommandContext(ctx, filepath.Join(root, binary), "rcat", "--config", filepath.Join(root, "peers.conf"), "--size", fmt.Sprint(current.Size()), "--sftp-disable-hashcheck", "--sftp-shell-type", "none", "--retries", "1", "--low-level-retries", "1", "--", c.Peer+":"+c.Stage)
	cmd.Stdin = reader
	if err = cmd.Run(); err != nil {
		return errors.New("发送端无法完成 SFTP 写入，请检查两机之间的 SSH 登录、目标磁盘空间和写权限")
	}
	final, err := f.Stat()
	if err != nil || reader.done != current.Size() || !current.ModTime().Equal(final.ModTime()) || current.Size() != final.Size() {
		return errors.New("传输期间源文件已变化")
	}
	return emit(DirectEvent{State: "sent", Bytes: reader.done, SHA256: hex.EncodeToString(hash.Sum(nil))})
}
