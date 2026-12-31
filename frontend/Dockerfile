FROM node:26-trixie-slim AS build
WORKDIR /web
ENV NEXT_TELEMETRY_DISABLED=1
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# 화면 서버가 요청을 넘길 API 주소. 빌드할 때 정해진다
ARG API_URL=http://api:8000
RUN API_URL=$API_URL npm run build

FROM node:26-trixie-slim
WORKDIR /web
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
COPY --from=build /web/.next/standalone ./
COPY --from=build /web/.next/static ./.next/static
COPY --from=build /web/public ./public
# 관리자 권한 없이 실행한다
USER node
EXPOSE 3000
CMD ["node", "server.js"]
