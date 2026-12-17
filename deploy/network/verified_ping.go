package g0network

import (
	"context"
	"errors"
	"net/netip"
	"time"

	"tailscale.com/ipn/ipnstate"
	"tailscale.com/tailcfg"
)

// 每次允许慢中继等待 8 秒。五次之间共等待 2 秒，另留 2 秒读取本机状态。
const (
	attemptTimeout = 8 * time.Second
	ProbeTimeout   = 5*attemptTimeout + 4*time.Second
)

// 路径发现和加密连通性是同一目标的两个独立条件。并发发送使两者覆盖同一个时间窗口，
// 避免高延迟 DERP 消耗两次往返。即使发现了直接端点，TSMP 未确认也不算成功。
func verifiedPing(parent context.Context, client Client, addr netip.Addr) (*ipnstate.PingResult, error) {
	ctx, cancel := context.WithTimeout(parent, attemptTimeout)
	defer cancel()
	encrypted := make(chan error, 1)
	go func() {
		data, err := client.Ping(ctx, addr, tailcfg.PingTSMP)
		if err == nil && (data == nil || data.Err != "") {
			err = errors.New("加密数据通道未确认")
		}
		encrypted <- err
	}()
	path, err := client.Ping(ctx, addr, tailcfg.PingDisco)
	if err != nil || path == nil || path.Err != "" {
		cancel()
		<-encrypted
		return path, err
	}
	if dataErr := <-encrypted; dataErr != nil {
		return nil, dataErr
	}
	return path, ctx.Err()
}
