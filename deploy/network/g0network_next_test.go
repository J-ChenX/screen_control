package g0network

import (
	"context"
	"net/netip"
	"testing"
	"time"

	"tailscale.com/ipn/ipnstate"
	"tailscale.com/tailcfg"
)

// 同一轮的两种 ping 必须都已发出才能收到回答。无需真的等待慢中继。
type slowRelay struct {
	fakeClient
	discovery, encrypted chan struct{}
}

func (c *slowRelay) Ping(ctx context.Context, ip netip.Addr, kind tailcfg.PingType) (*ipnstate.PingResult, error) {
	if deadline, ok := ctx.Deadline(); !ok || time.Until(deadline) < 6*time.Second {
		return nil, context.DeadlineExceeded
	}
	sent, other := c.discovery, c.encrypted
	if kind == tailcfg.PingTSMP {
		sent, other = other, sent
	}
	sent <- struct{}{}
	select {
	case <-other:
		return c.fakeClient.Ping(ctx, ip, kind)
	case <-ctx.Done():
		return nil, ctx.Err()
	case <-time.After(time.Second):
		return nil, context.DeadlineExceeded
	}
}

func TestSlowRelayRequiresConcurrentEncryptedPing(t *testing.T) {
	request := Request{Source: "jiang-chenx", Nodes: Registry{"jiang-chenx": "node-win", "nix": "node-nix"}}
	if ProbeTimeout < 5*attemptTimeout+2*time.Second {
		t.Fatal("总时限不足以完成五次探测")
	}
	for _, fail := range []bool{false, true} {
		c := &slowRelay{fakeClient: fakeClient{self: "node-win", responses: []*ipnstate.PingResult{{DERPRegionID: 1, LatencySeconds: 2.6}}, dataFails: fail}, discovery: make(chan struct{}, 1), encrypted: make(chan struct{}, 1)}
		out, err := probe(context.Background(), c, request, 0)
		if err != nil || c.count != 5 || c.dataCount != 5 {
			t.Fatalf("没有完成独立的路径和加密验证: %+v %v", out, err)
		}
		r := out.Results[0]
		if fail {
			if r.Path != "timeout" || r.Responses != 0 || r.RTTMs != nil {
				t.Fatalf("只有路径发现结果: %+v", r)
			}
		} else if r.Path != "derp" || r.Responses != 5 || r.RTTMs == nil || *r.RTTMs != 2600 {
			t.Fatalf("慢中继结果错误: %+v", r)
		}
	}
}

func TestNetworkIPv6LinkRequiresNarrowConfiguredPrefix(t *testing.T) {
	peer := netip.MustParseAddr("2001:db8:1::2")
	for _, tc := range []struct {
		local string
		want  bool
	}{
		{"2001:db8:1::1/64", true},
		{"2001:db8:1::1/48", false},
		{"2001:db8:1::1/128", false},
		{"2001:db8:1::2/64", false},
		{"2001:db8:2::1/64", false},
		{"192.168.1.1/24", false},
		{"::/0", false},
	} {
		if sameIPv6Link(netip.MustParsePrefix(tc.local), peer) != tc.want {
			t.Errorf("前缀判断错误 %s", tc.local)
		}
	}
	for _, mac := range [][]byte{nil, make([]byte, 6), {1, 2, 3, 4, 5, 6}, {2, 3, 4}} {
		if unicastMAC(mac) {
			t.Errorf("不能使用无效或组播硬件地址")
		}
	}
	if !unicastMAC([]byte{2, 3, 4, 5, 6, 7}) {
		t.Error("合法的单播地址应可用")
	}
}
