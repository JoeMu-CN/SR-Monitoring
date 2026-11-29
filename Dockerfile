FROM node:24-alpine AS frontend-build

WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
# 只产出可发布产物：`npm run build` 已含 `tsc --noEmit`。
# 全量单元测试是发布门禁，显式用 scripts/test-frontend.ps1 执行，
# 不放进镜像构建，避免与改动无关的偶发用例阻断构建。
RUN npm run build

FROM python:3.12-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY backend/pyproject.toml ./pyproject.toml
COPY backend/app ./app
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple ".[dev]"

COPY backend/alembic.ini ./alembic.ini
COPY backend/alembic ./alembic
COPY backend/tests ./tests
COPY --from=frontend-build /frontend/dist ./app/static

EXPOSE 8080

CMD ["sh", "-c", "alembic upgrade ${ALEMBIC_UPGRADE_TARGET:-head} && uvicorn app.main:app --host 0.0.0.0 --port 8080"]
