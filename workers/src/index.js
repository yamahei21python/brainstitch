// Cloudflare Workers エントリポイント（素の fetch handler、SDK 依存なし）。
// バインディング: DB (D1), DESIRED_KV (KV), secret ADMIN_TOKEN_SHA256（任意）。

import { createHandler } from "./router.js";
import { createD1Store } from "./store-d1.js";

export default {
  async fetch(request, env) {
    const handler = createHandler({
      store: createD1Store(env),
      adminTokenHash: env.ADMIN_TOKEN_SHA256 || null,
    });
    return handler(request);
  },
};
