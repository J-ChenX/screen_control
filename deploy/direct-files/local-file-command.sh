#!/bin/sh
# 门户回连本机时，这把专用密钥仅能运行两个固定的普通用户文件进程。
case "$SSH_ORIGINAL_COMMAND" in
    'exec "$HOME/.local/lib/screen-control-files/current/screen-control-files"')
        exec "$HOME/.local/lib/screen-control-files/current/screen-control-files" ;;
    'exec "$HOME/.local/lib/screen-control-direct/current/screen-control-direct"')
        exec "$HOME/.local/lib/screen-control-direct/current/screen-control-direct" ;;
    *) exit 1 ;;
esac
