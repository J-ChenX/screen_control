package g0network

import (
	"net"
	"net/netip"
)

// 全球单播 IPv6 也可以在同一局域网内直连。只核对已经通过 DISCO 和 TSMP 的真实端点，
// 不用虚拟地址、延迟或网络名称推断位置。缺少接口或邻居证据时保持 internet。
func localIPv6Peer(ip netip.Addr) bool {
	if !ip.Is6() || !ip.IsGlobalUnicast() || ip.IsPrivate() || ip.Is4In6() {
		return false
	}
	interfaces, err := net.Interfaces()
	if err != nil {
		return false
	}
	for _, nic := range interfaces {
		if nic.Flags&net.FlagUp == 0 || nic.Flags&(net.FlagLoopback|net.FlagPointToPoint) != 0 || len(nic.HardwareAddr) != 6 {
			continue
		}
		addrs, err := nic.Addrs()
		if err != nil {
			continue
		}
		for _, addr := range addrs {
			prefix, err := netip.ParsePrefix(addr.String())
			if err == nil && sameIPv6Link(prefix, ip) {
				if hasIPv6Neighbor(nic.Index, ip) {
					return true
				}
				break
			}
		}
	}
	return false
}

func sameIPv6Link(prefix netip.Prefix, ip netip.Addr) bool {
	return prefix.Bits() >= 64 && prefix.Bits() < 128 && prefix.Addr().Is6() &&
		prefix.Addr() != ip && prefix.Contains(ip)
}

func unicastMAC(mac []byte) bool {
	return len(mac) == 6 && mac[0]&1 == 0 && (mac[0]|mac[1]|mac[2]|mac[3]|mac[4]|mac[5]) != 0
}
