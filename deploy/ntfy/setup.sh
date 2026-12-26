#!/usr/bin/env bash
# 一键部署自建 ntfy 推送服务（Docker Compose + Caddy 自动 HTTPS）
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -f .env ]; then
  DOMAIN="${DOMAIN:-}"
  if [ -z "$DOMAIN" ] && [ -t 0 ]; then
    read -r -p "请输入推送服务域名（例如 mypush.duckdns.org 或 1.2.3.4.sslip.io）: " DOMAIN
  fi
  ADMIN_PASSWORD="$(openssl rand -hex 12 2>/dev/null || head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  BOT_PASSWORD="$(openssl rand -hex 12 2>/dev/null || head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  cat > .env <<EOF
DOMAIN=${DOMAIN:-push.example.com}
NTFY_ADMIN_USER=admin
NTFY_ADMIN_PASSWORD=${ADMIN_PASSWORD}
NTFY_BOT_USER=4ksj
NTFY_BOT_PASSWORD=${BOT_PASSWORD}
NTFY_TOPIC=4ksj-push
EOF
  chmod 600 .env
  echo "已生成 .env（包含随机密码，请妥善保存）。"
fi

set -a
# shellcheck disable=SC1091
. ./.env
set +a

if [ -z "${DOMAIN:-}" ] || [ "$DOMAIN" = "push.example.com" ]; then
  echo "请先编辑 $(pwd)/.env，把 DOMAIN 改成解析到本机的真实域名，然后重新运行本脚本。" >&2
  exit 1
fi

SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  SUDO="sudo"
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "未检测到 Docker，正在使用官方脚本安装 Docker..."
  curl -fsSL https://get.docker.com | $SUDO sh
  $SUDO systemctl enable --now docker || true
fi

DOCKER="docker"
if ! docker info >/dev/null 2>&1; then
  DOCKER="$SUDO docker"
fi

if ! $DOCKER compose version >/dev/null 2>&1; then
  echo "需要 Docker Compose v2（docker compose），请先升级 Docker。" >&2
  exit 1
fi

# 放行系统防火墙的 80/443（Oracle 等云厂商还需要在网页控制台的安全列表/防火墙放行）
if command -v ufw >/dev/null 2>&1 && $SUDO ufw status 2>/dev/null | grep -q "Status: active"; then
  $SUDO ufw allow 80/tcp >/dev/null || true
  $SUDO ufw allow 443/tcp >/dev/null || true
fi
if command -v iptables >/dev/null 2>&1; then
  $SUDO iptables -C INPUT -p tcp --dport 80 -j ACCEPT 2>/dev/null || $SUDO iptables -I INPUT 1 -p tcp --dport 80 -j ACCEPT
  $SUDO iptables -C INPUT -p tcp --dport 443 -j ACCEPT 2>/dev/null || $SUDO iptables -I INPUT 1 -p tcp --dport 443 -j ACCEPT
  if command -v netfilter-persistent >/dev/null 2>&1; then
    $SUDO netfilter-persistent save >/dev/null 2>&1 || true
  fi
fi

echo "启动 ntfy 与 Caddy（首次启动 Caddy 会自动申请 Let's Encrypt 证书）..."
$DOCKER compose up -d

echo "等待 ntfy 就绪..."
READY=0
for _ in $(seq 1 40); do
  if curl -fsS http://127.0.0.1:2586/v1/health >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 1
done
if [ "$READY" -ne 1 ]; then
  echo "ntfy 未能就绪，请查看日志：$DOCKER compose logs ntfy" >&2
  exit 1
fi

user_exists() {
  $DOCKER compose exec -T ntfy ntfy user list 2>/dev/null | grep -q "user ${1} "
}

if ! user_exists "$NTFY_ADMIN_USER"; then
  $DOCKER compose exec -T -e "NTFY_PASSWORD=$NTFY_ADMIN_PASSWORD" ntfy ntfy user add --role=admin "$NTFY_ADMIN_USER" >/dev/null
  echo "已创建管理员账号：$NTFY_ADMIN_USER"
fi

if ! user_exists "$NTFY_BOT_USER"; then
  $DOCKER compose exec -T -e "NTFY_PASSWORD=$NTFY_BOT_PASSWORD" ntfy ntfy user add "$NTFY_BOT_USER" >/dev/null
  echo "已创建机器人账号：$NTFY_BOT_USER"
fi

$DOCKER compose exec -T ntfy ntfy access "$NTFY_BOT_USER" "$NTFY_TOPIC" write-only >/dev/null

TOKEN_FILE=".github-token"
if [ ! -s "$TOKEN_FILE" ]; then
  $DOCKER compose exec -T ntfy ntfy token add --label=github-actions "$NTFY_BOT_USER" | tr -d '\r' | grep -o 'tk_[^ ]*' | head -1 > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
fi
TOKEN="$(cat "$TOKEN_FILE")"

cat <<EOF

============================================================
自建推送服务已启动
============================================================
服务地址：https://${DOMAIN}
订阅主题：${NTFY_TOPIC}

【App / 网页登录账号】
用户名：${NTFY_ADMIN_USER}
密码：   ${NTFY_ADMIN_PASSWORD}

【GitHub Actions 机器人 Token（仅写入权限）】
${TOKEN}

把下面三项填到 GitHub 仓库：
  方式 A（推荐，项目已内置支持）—— Settings → Secrets and variables → Actions
    Variables：V2FREE_NTFY_URL   = https://${DOMAIN}
    Variables：V2FREE_NTFY_TOPIC = ${NTFY_TOPIC}
    Secrets：  V2FREE_NTFY_TOKEN = ${TOKEN}
  如果也想让 4ksj.org 登录任务推送：
    Variables：FOURKSJ_NTFY_URL / FOURKSJ_NTFY_TOPIC（同上的地址和主题）
    Secrets：  FOURKSJ_NTFY_TOKEN（同上的 Token）

【手机 App】
  安装 ntfy（iOS App Store / Android Google Play 或 F-Droid）
  在 App 里添加服务器 https://${DOMAIN}，用上面的管理员账号登录，订阅主题 ${NTFY_TOPIC}
  iPhone 首次建议在 App 设置里把“Use ntfy.sh as upstream”保持开启（即时唤醒，正文仍从你的服务器读取）

【常用运维命令（在本目录执行）】
  查看日志：${DOCKER} compose logs -f --tail=100
  重启服务：${DOCKER} compose restart
  更新镜像：${DOCKER} compose pull && ${DOCKER} compose up -d
  备份数据：${DOCKER} compose exec -T ntfy cat /var/lib/ntfy/user.db > user.db.bak
============================================================
EOF
