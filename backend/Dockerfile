FROM python:3.13-slim-trixie
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /bin/

WORKDIR /matdae/backend
ENV PATH="/matdae/backend/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-default-groups --no-cache
COPY app ./app

# 관리자 권한 없이 실행한다
RUN useradd --system matdae && mkdir -p /data/uploads && chown matdae /data/uploads
USER matdae

EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000"]
