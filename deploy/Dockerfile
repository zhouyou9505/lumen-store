# Lumen Store 官方镜像（仅标准库，无需 pip install）
# 构建：docker build -f deploy/Dockerfile -t lumen-store .
# 运行：docker run -d --name lumen-store --restart always -p 8787:8787 \
#          -e GITHUB_TOKEN=ghp_xxx -v lumen-data:/app/data lumen-store
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    LUMEN_HOST=0.0.0.0 \
    LUMEN_PORT=8787 \
    LUMEN_DATA_DIR=/app/data

WORKDIR /app

# 服务端、网页管理端、客户端与内置图标缓存（纯标准库，无第三方依赖）
COPY server ./server
COPY web ./web
COPY client ./client
COPY data/icons ./data/icons

# 数据目录（首次挂载空卷时 Docker 会把镜像内的 icons 复制进卷）
VOLUME ["/app/data"]
EXPOSE 8787

HEALTHCHECK --interval=60s --timeout=5s --start-period=15s --retries=3 \
  CMD python3 -c "import urllib.request,os,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('LUMEN_PORT','8787'), timeout=4).status==200 else 1)"

CMD ["python3", "-m", "server.main"]
