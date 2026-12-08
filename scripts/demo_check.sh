#!/usr/bin/env bash
# 驾途智排 Agent —— 演示前 30 秒自检
# 用法: bash /opt/jiatu-agent/scripts/demo_check.sh
set -uo pipefail
P=/opt/jiatu-agent
PORT1=8011
PORT2=8012
DOMAIN="https://jiatu.ym-forever.cn"

ok(){ printf '  \033[32m[OK]\033[0m %s\n' "$1"; }
bad(){ printf '  \033[31m[!!]\033[0m %s\n' "$1"; }

echo "== 1. 容器 =="
for c in jiatu-agent-app-1 jiatu-agent-app2-1 jiatu-agent-redis-1; do
  s=$(docker inspect -f '{{.State.Status}}/{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$c" 2>/dev/null)
  case "$s" in
    running/healthy) ok "$c  $s" ;;
    *)               bad "$c  ${s:-不存在}" ;;
  esac
done

echo "== 2. 端口 =="
for p in $PORT1 $PORT2; do
  if ss -ltn 2>/dev/null | grep -q ":$p "; then ok "127.0.0.1:$p 监听中"; else bad "127.0.0.1:$p 未监听"; fi
done

echo "== 3. 健康检查 =="
for p in $PORT1 $PORT2; do
  r=$(curl -s -m 5 "http://127.0.0.1:$p/health" || true)
  [[ "$r" == *'"status":"ok"'* ]] && ok "$p -> $r" || bad "$p -> ${r:-无响应}"
done

echo "== 4. 公网入口 =="
code=$(curl -s -m 8 -o /dev/null -w '%{http_code}' "$DOMAIN/login" || echo 000)
[[ "$code" == "200" ]] && ok "$DOMAIN/login -> 200" || bad "$DOMAIN/login -> $code"

echo "== 5. 关键文件 =="
for f in "$P/.env" "$P/docker-compose.yml" "$P/app/main.py" "$P/data/langgraph.sqlite"; do
  [[ -e "$f" ]] && ok "$f" || bad "$f 缺失"
done
echo "== 自检结束 =="
