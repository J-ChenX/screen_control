package g0network

import (
	"net/netip"
	"unsafe"

	"golang.org/x/sys/windows"
)

var getIPNetEntry2 = windows.NewLazySystemDLL("iphlpapi.dll").NewProc("GetIpNetEntry2")

// MIB_IPNET_ROW2，SOCKADDR_INET 用等长的 IPv6 成员。仅查询指定接口上的单个邻居。
// https://learn.microsoft.com/windows/win32/api/netioapi/ns-netioapi-mib_ipnet_row2
type ipNetRow struct {
	Address          windows.RawSockaddrInet6
	Index            uint32
	LUID             uint64
	MAC              [32]byte
	Length           uint32
	State            uint32
	Flags            uint8
	ReachabilityTime uint32
}

func hasIPv6Neighbor(index int, ip netip.Addr) bool {
	row := ipNetRow{Index: uint32(index)}
	row.Address.Family = windows.AF_INET6
	row.Address.Addr = ip.As16()
	if getIPNetEntry2.Find() != nil {
		return false
	}
	rc, _, _ := getIPNetEntry2.Call(uintptr(unsafe.Pointer(&row)))
	// NL_NEIGHBOR_STATE 的 Probe、Delay、Stale、Reachable 有动态邻居解析结果。
	// 拒绝路由器、不可达、地址解析中和静态表项。
	return rc == 0 && row.Index == uint32(index) && row.Address.Addr == ip.As16() && row.Flags&3 == 0 &&
		row.State >= 2 && row.State <= 5 && row.Length == 6 && unicastMAC(row.MAC[:6])
}
