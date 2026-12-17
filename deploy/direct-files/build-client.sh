#!/usr/bin/env bash
# 在匹配线上桥接客户端的源码副本上应用文件页改动，保留原构建与工作区。
set -euo pipefail
src=$(realpath "${1:?请指定匹配的 web 源目录}")
out=$(realpath -m "${2:?请指定新的构建目录}")
here=$(cd "$(dirname "$0")" && pwd)
mkdir "$out"
# Work on source files only. Keep dependencies and private environment files out of the copy.
test -x "$src/node_modules/.bin/tsc" || { echo "请先在桥接 web 目录安装锁定依赖" >&2; exit 1; }
mkdir "$out/web"
(cd "$src" && tar --exclude=node_modules --exclude=.git --exclude=dist --exclude='.env*' --exclude='*.tsbuildinfo' -cf - .) | tar -xf - -C "$out/web"
ln -s "$src/node_modules" "$out/web/node_modules"
cd "$out/web"
patch --batch --forward --fuzz=0 -p1 < "$here/web.patch"
cp "$here"/{useDirectCopy,fileRecovery,fileRecovery.test}.ts src/features/files/
./node_modules/.bin/tsc -b --force
./node_modules/.bin/vitest run
./node_modules/.bin/vite build
