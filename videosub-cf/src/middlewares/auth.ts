import { bearerAuth } from "hono/bearer-auth";
import type { Env } from "../index";
import { verify } from "../utils/auth";
import { getKV } from "../utils/context";

/** The accepted bearer tokens live only in KV's `token` value. */
export const auth = bearerAuth<{ Bindings: Env }>({
  verifyToken: async (token) => verify(token, await getKV().get("token")),
  noAuthenticationHeader: { message: { status: 401, message: "unauthorized", data: null } },
  invalidAuthenticationHeader: { message: { status: 400, message: "unauthorized", data: null } },
  invalidToken: { message: { status: 401, message: "unauthorized", data: null } },
});
