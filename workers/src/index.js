// Cloudflare Workers エントリポイント（素の fetch handler、SDK 依存なし）。
// バインディング: DB (D1), DESIRED_KV (KV), secret ADMIN_TOKEN_SHA256（任意）。

import { createHandler } from "./router.js";
import { createD1Store } from "./store-d1.js";

export default {
  async fetch(request, env) {
    const handler = createHandler({
      store: createD1Store(env),
      adminTokenHash: env.ADMIN_TOKEN_SHA256 || null,
      // 既定で X-Brain-Timestamp / X-Brain-Signature を必須にする
      // （REQUIRE_REQUEST_SIGNATURE=0 で無効化可）。
      requireSignature: env.REQUIRE_REQUEST_SIGNATURE !== "0",
      rateLimitPerMin: Number.parseInt(env.RATE_LIMIT_PER_MIN || "60", 10),
      ipRateLimitPerMin: Number.parseInt(
        env.IP_RATE_LIMIT_PER_MIN || "120", 10),
    });
    return handler(request);
  },
};
