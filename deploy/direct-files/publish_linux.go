package g0files

import "golang.org/x/sys/unix"

// 重命名由内核以不覆盖模式执行，也适用于不支持硬链接的目标卷。
func publishNew(source, destination string) error {
	return unix.Renameat2(unix.AT_FDCWD, source, unix.AT_FDCWD, destination, unix.RENAME_NOREPLACE)
}
