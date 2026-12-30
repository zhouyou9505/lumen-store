#!/usr/bin/env bash
# 安装 Lumen Store 为 systemd 常驻服务（默认用户级；--system 需 root）。
# 功能：开机自启 + 崩溃自动拉起 + 定时同步（由服务进程内置调度器每 30 分钟执行）。
#
# 用法：
#   bash deploy/install-service.sh                 # 用户级（推荐），监听 0.0.0.0:8787
#   bash deploy/install-service.sh --port 9000     # 自定义端口
#   bash deploy/install-service.sh --interval 600  # 自定义同步间隔（秒，最小 60）
#   bash deploy/install-service.sh --system        # 系统级（sudo）
#   bash deploy/install-service.sh --uninstall     # 卸载
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_NAME="lumen-store"
TIMER_NAME="lumen-digest"
if [ -x /usr/bin/python3 ]; then PYTHON=/usr/bin/python3; else PYTHON="$(command -v python3 || true)"; fi
HOST="0.0.0.0"
PORT=""
INTERVAL=""
MODE="user"
ACTION="install"

while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="${2:-}"; PORT_SET=1; shift 2 ;;
    --host) HOST="${2:-}"; HOST_SET=1; shift 2 ;;
    --interval) INTERVAL="${2:-}"; INTERVAL_SET=1; shift 2 ;;
    --system) MODE="system"; shift ;;
    --uninstall) ACTION="uninstall"; shift ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "未知参数：$1" >&2; exit 2 ;;
  esac
done

if [ -z "$PYTHON" ]; then echo "找不到 python3，请先安装 Python 3.10+" >&2; exit 1; fi
PORT="${PORT:-8787}"
if [ "$MODE" = "system" ] && [ "$(id -u)" -ne 0 ]; then
  echo "系统级安装需要 root：sudo bash $0 --system" >&2; exit 1
fi

if [ "$MODE" = "system" ]; then
  UNIT_DIR="/etc/systemd/system"
  ENV_FILE="/etc/lumen-store.env"
  SYSTEMCTL="systemctl"
else
  UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  ENV_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/lumen-store/lumen.env"
  SYSTEMCTL="systemctl --user"
fi
UNIT_FILE="$UNIT_DIR/$SERVICE_NAME.service"
if [ "$MODE" = "system" ]; then
  DIGEST_OUT="/var/lib/lumen-store/search-digest.md"
else
  DIGEST_OUT="${XDG_DATA_HOME:-$HOME/.local/share}/lumen-store/search-digest.md"
fi

if [ "$ACTION" = "uninstall" ]; then
  $SYSTEMCTL disable --now "$TIMER_NAME.timer" 2>/dev/null || true
  $SYSTEMCTL disable --now "$SERVICE_NAME.service" 2>/dev/null || true
  rm -f "$UNIT_FILE" "$UNIT_DIR/$TIMER_NAME.service" "$UNIT_DIR/$TIMER_NAME.timer"
  $SYSTEMCTL daemon-reload 2>/dev/null || true
  echo "已卸载 $SERVICE_NAME.service 与 $TIMER_NAME.timer（数据目录未删除：$APP_DIR/data）"
  exit 0
fi

# 1) 环境文件（只在不存在时创建，避免覆盖已有 GITHUB_TOKEN）
mkdir -p "$(dirname "$ENV_FILE")"
if [ ! -f "$ENV_FILE" ]; then
  cat > "$ENV_FILE" <<EOF
# Lumen Store 环境变量（修改后执行：$SYSTEMCTL restart $SERVICE_NAME）
LUMEN_HOST=$HOST
LUMEN_PORT=$PORT
${INTERVAL:+LUMEN_SYNC_INTERVAL=$INTERVAL}
# 强烈建议填写：GitHub 匿名 API 只有 60 次/小时，配置后为 5000 次/小时
# GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxx
# 需要保护手动同步接口时设置（POST /api/sync 需带 X-Admin-Token）
# LUMEN_ADMIN_TOKEN=
EOF
  echo "已创建环境文件：$ENV_FILE"
else
  echo "沿用已有环境文件：$ENV_FILE"
  # 命令行显式指定的参数写回已有的环境文件
  [ -n "${PORT_SET:-}" ] && sed -i "s|^LUMEN_PORT=.*|LUMEN_PORT=$PORT|" "$ENV_FILE"
  [ -n "${HOST_SET:-}" ] && sed -i "s|^LUMEN_HOST=.*|LUMEN_HOST=$HOST|" "$ENV_FILE"
  [ -n "${INTERVAL_SET:-}" ] && { grep -q "^LUMEN_SYNC_INTERVAL=" "$ENV_FILE" && sed -i "s|^LUMEN_SYNC_INTERVAL=.*|LUMEN_SYNC_INTERVAL=$INTERVAL|" "$ENV_FILE" || echo "LUMEN_SYNC_INTERVAL=$INTERVAL" >> "$ENV_FILE"; }
  grep -q "^LUMEN_PORT=" "$ENV_FILE" || echo "LUMEN_PORT=$PORT" >> "$ENV_FILE"
  grep -q "^LUMEN_HOST=" "$ENV_FILE" || echo "LUMEN_HOST=$HOST" >> "$ENV_FILE"
fi

# 1.5) 端口占用检查：若端口被别的进程占用（例如临时用 python3 -m server.main 起的实例），
#      直接启动会进入重启循环，这里提前报错并给出处理办法。
if $SYSTEMCTL is-active --quiet "$SERVICE_NAME.service" 2>/dev/null; then
  echo "检测到 $SERVICE_NAME 服务已在运行，将更新配置并重启。"
else
  if "$PYTHON" - "$PORT" <<'PY' 2>/dev/null
import socket, sys
s = socket.socket()
s.settimeout(1)
try:
    s.connect(("127.0.0.1", int(sys.argv[1])))
except OSError:
    sys.exit(1)
sys.exit(0)
PY
  then
    HOLDER="$(ss -ltnp 2>/dev/null | grep ":$PORT " | head -1 || true)"
    echo "端口 $PORT 已被占用，无法启动常驻服务。" >&2
    [ -n "$HOLDER" ] && echo "  占用者：$HOLDER" >&2
    echo "  如果是临时实例，先停止它：pkill -f 'server.main'，然后重新运行本脚本（或换端口：--port 9000）。" >&2
    exit 1
  fi
fi

# 2) 渲染 systemd 单元
mkdir -p "$UNIT_DIR"
sed -e "s|__APP_DIR__|$APP_DIR|g" \
    -e "s|__PYTHON__|$PYTHON|g" \
    -e "s|__ENV_FILE__|$ENV_FILE|g" \
    "$APP_DIR/deploy/$SERVICE_NAME.service" > "$UNIT_FILE"
echo "已写入单元文件：$UNIT_FILE"

# 2.5) 全网搜索汇总定时器：每小时把新搜索记录汇总成待补充软件清单（本地任务）
sed -e "s|__APP_DIR__|$APP_DIR|g" \
    -e "s|__PYTHON__|$PYTHON|g" \
    -e "s|__ENV_FILE__|$ENV_FILE|g" \
    -e "s|__DIGEST_OUT__|$DIGEST_OUT|g" \
    "$APP_DIR/deploy/$TIMER_NAME.service" > "$UNIT_DIR/$TIMER_NAME.service"
sed -e "s|__APP_DIR__|$APP_DIR|g" "$APP_DIR/deploy/$TIMER_NAME.timer" > "$UNIT_DIR/$TIMER_NAME.timer"
echo "已写入定时任务：$UNIT_DIR/$TIMER_NAME.timer → 清单输出：$DIGEST_OUT"

# 3) 启动并设为开机自启
$SYSTEMCTL daemon-reload
$SYSTEMCTL enable --now "$SERVICE_NAME.service"
$SYSTEMCTL enable --now "$TIMER_NAME.timer" 2>/dev/null || echo "提示：未能启用 $TIMER_NAME.timer，可手动运行 python3 scripts/search_digest.py"
if [ "$MODE" = "user" ]; then
  # 未登录时也保持运行（需要 polkit 授权，失败不影响已启动的服务）
  loginctl enable-linger "$USER" 2>/dev/null || echo "提示：未能开启 linger，注销后服务可能停止；可运行 sudo loginctl enable-linger $USER"
fi

sleep 1
$SYSTEMCTL --no-pager --lines=0 status "$SERVICE_NAME.service" || true
echo
echo "完成。常用命令："
echo "  查看状态：$SYSTEMCTL status $SERVICE_NAME"
echo "  查看日志：journalctl ${MODE/user/--user} -u $SERVICE_NAME -f"
echo "  重启服务：$SYSTEMCTL restart $SERVICE_NAME"
echo "  手动同步：curl -X POST http://127.0.0.1:${PORT:-8787}/api/sync"
echo "  管理端  ：http://127.0.0.1:${PORT:-8787}"
echo "  搜索清单：$DIGEST_OUT（每小时刷新，也可手动执行 python3 scripts/search_digest.py）"
