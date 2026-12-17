package g0network

import (
	"net/netip"
	"time"

	"github.com/jsimonetti/rtnetlink"
	"golang.org/x/sys/unix"
)

// 只读内核邻居表，不修改路由或发起额外的网络探测。
func hasIPv6Neighbor(index int, ip netip.Addr) bool {
	c, err := rtnetlink.Dial(nil)
	if err != nil {
		return false
	}
	defer c.Close()
	if c.SetReadDeadline(time.Now().Add(150*time.Millisecond)) != nil {
		return false
	}
	entries, err := c.Neigh.List()
	if err != nil {
		return false
	}
	for _, n := range entries {
		if n.Index != uint32(index) || n.Family != unix.AF_INET6 || n.Attributes == nil ||
			n.Flags&(unix.NTF_ROUTER|unix.NTF_PROXY) != 0 ||
			n.State&(unix.NUD_REACHABLE|unix.NUD_STALE|unix.NUD_DELAY|unix.NUD_PROBE) == 0 {
			continue
		}
		if n.Attributes.Address.Equal(ip.AsSlice()) && unicastMAC(n.Attributes.LLAddress) {
			return true
		}
	}
	return false
}
