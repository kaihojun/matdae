import type { NextConfig } from "next";

// 빌드할 때 정해진다. Docker에서는 compose.yaml이 http://api:8000을 넣는다
const API_URL = process.env.API_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // 브라우저는 화면 서버에만 요청하고, 화면 서버가 API로 넘긴다
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_URL}/api/:path*` }];
  },
  experimental: {
    // 넘기는 요청은 기본 10MB에서 잘린다. 10MB 파일에 전송 정보가 붙어도 들어가게 늘린다
    proxyClientMaxBodySize: "11mb",
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
