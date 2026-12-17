package g0bridge

import (
	"context"
	"slices"
	"testing"
	"time"

	"screencontrol.local/screen-control/internal/g0network"
)

func TestNetworkRoundAllowsSlowSSHAndFivePings(t *testing.T) {
	x := networkFixture(t)
	x.probe = func(ctx context.Context, source string) ([]g0network.Result, error) {
		deadline, ok := ctx.Deadline()
		if !ok || time.Until(deadline) < g0network.ProbeTimeout+30*time.Second || time.Until(deadline) > 90*time.Second {
			t.Error("探针时限没有同时覆盖 SSH 和检测，或超出协调者等待上限")
		}
		return nil, context.DeadlineExceeded
	}
	x.run()
	for _, r := range x.snapshot().Results {
		if r.Path != "unavailable" || r.Attempts != 0 || r.Responses != 0 {
			t.Fatalf("入口失败被当作链路结果: %+v", r)
		}
	}
}

func TestNetworkSlowSSHStillUsesDirectAuthenticatedTarget(t *testing.T) {
	args := networkSSHOptions("user@device", "fixed-probe", "15", "10")
	for _, option := range []string{"ProxyJump=none", "ProxyCommand=none", "BatchMode=yes", "StrictHostKeyChecking=yes", "ClearAllForwardings=yes", "ForwardAgent=no", "ConnectTimeout=15", "ServerAliveInterval=10", "ConnectionAttempts=1"} {
		if !slices.Contains(args, option) {
			t.Errorf("缺少 %s", option)
		}
	}
	if !slices.Contains(networkSSHArgs("user@device", "script"), "ConnectTimeout=3") {
		t.Error("不可改变其他诊断的时限")
	}
}
